"""Pinned local BGE-M3 inference, public read-only download and resumable caches."""
from hashlib import sha1,sha256
import json
import math
from pathlib import Path
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from collections import deque

from .rag.storage import digest,file_digest,read_json,write_json

REPO='Xenova/bge-m3'
COMMIT='4de13258303883538bd53b696b452bf8099f0858'
MODEL='onnx/model_int8.onnx'
FILES=(MODEL,'tokenizer.json','tokenizer_config.json','config.json')


def git_blob_digest(data):
    return sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()


def download(directory,metadata):
    """Only selected public model assets; no Hugging Face credentials are read."""
    import httpx
    directory=Path(directory)
    if metadata.get('sha')!=COMMIT:raise ValueError('Unexpected pinned model revision')
    inventory={r['rfilename']:r for r in metadata['siblings']}
    directory.mkdir(parents=True,exist_ok=True)
    with httpx.Client(transport=httpx.HTTPTransport(local_address='0.0.0.0'),trust_env=False,
                      follow_redirects=True,timeout=120,headers={'User-Agent':'LegalGraphRAG-local-embedding/1.0'}) as client:
        for filename in FILES:
            info=inventory[filename];path=directory/filename;path.parent.mkdir(parents=True,exist_ok=True)
            expected=info.get('lfs',{}).get('sha256')
            if path.exists():
                data_ok=(path.stat().st_size==info['size'] and
                         (file_digest(path)==expected if expected else git_blob_digest(path.read_bytes())==info['blobId']))
                if not data_ok:raise ValueError('Existing model asset changed')
                continue
            temp=path.with_suffix(path.suffix+'.partial');size=0;start=time.monotonic()
            with client.stream('GET',f'https://huggingface.co/{REPO}/resolve/{COMMIT}/{filename}') as response:
                if response.status_code!=200:raise ValueError('Public model download HTTP_'+str(response.status_code))
                with temp.open('wb') as stream:
                    for block in response.iter_bytes(1024*1024):stream.write(block);size+=len(block)
            valid=(size==info['size'] and
                   (file_digest(temp)==expected if expected else git_blob_digest(temp.read_bytes())==info['blobId']))
            if not valid:raise ValueError('Downloaded model checksum mismatch')
            temp.rename(path)
            print(json.dumps({'event':'model_asset_ready','file':filename,'bytes':size,'seconds':round(time.monotonic()-start,2)}),flush=True)
    manifest=dict(repository=REPO,commit=COMMIT,upstream_model='BAAI/bge-m3',conversion='Xenova ONNX INT8',
        files={name:file_digest(directory/name) for name in FILES},model_file=MODEL,pooling='cls',normalize=True,
        prefix=None,max_tokens=8192,dimension=1024,no_paid_api=True)
    path=directory/'manifest.json'
    if path.exists() and read_json(path)!=manifest:raise ValueError('Model manifest changed')
    if not path.exists():write_json(path,manifest,exclusive=True)
    return manifest


class OnnxBgeEmbedding:
    model_id='Xenova/bge-m3/onnx-int8'
    is_test_double=False
    def __init__(self,directory,cache,*,threads=4,batch_size=1,workers=2):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.directory=Path(directory);self.manifest=read_json(self.directory/'manifest.json')
        if (self.manifest['repository'],self.manifest['commit'],self.manifest['model_file'])!=(REPO,COMMIT,MODEL):
            raise ValueError('Unrecognized model identity')
        for name,expected in self.manifest['files'].items():
            if file_digest(self.directory/name)!=expected:raise ValueError('Changed local model file')
        self.inference_config=dict(runtime='onnxruntime',runtime_version=ort.__version__,provider='CPUExecutionProvider',
            threads=threads,batch_size=batch_size,document_workers=workers,query_batch_size=1)
        self.revision=digest(dict(assets={k:self.manifest[k] for k in ['repository','commit','files','pooling','normalize','prefix','max_tokens','dimension']},inference=self.inference_config))
        self.cache=Path(cache);self.cache.mkdir(parents=True,exist_ok=True)
        self.tokenizer=Tokenizer.from_file(str(self.directory/'tokenizer.json'))
        self.tokenizer.no_truncation()
        self.tokenizer.enable_padding(pad_id=1,pad_token='<pad>')
        options=ort.SessionOptions();options.intra_op_num_threads=threads;options.inter_op_num_threads=1
        options.enable_cpu_mem_arena=False;options.log_severity_level=3
        self.session=ort.InferenceSession(str(self.directory/MODEL),sess_options=options,providers=['CPUExecutionProvider'])
        self.input_names={x.name for x in self.session.get_inputs()}
        outputs=[x.name for x in self.session.get_outputs()]
        self.output_name='last_hidden_state' if 'last_hidden_state' in outputs else 'sentence_embedding'
        if self.output_name not in outputs:raise ValueError('Unsupported embedding output')
        self.batch_size=batch_size;self.workers=workers;self.tokenizer_lock=threading.Lock()
        self.inference_sequences=0;self.cache_hits=0;self.query_inferences=0;self.max_tokens_seen=0

    def _cache_path(self,text):
        return self.cache/(digest([self.model_id,self.revision,text])+'.json')

    def _infer(self,texts):
        import numpy as np
        with self.tokenizer_lock:
            self.tokenizer.no_padding()
            encodings=self.tokenizer.encode_batch(texts,add_special_tokens=True)
            longest=max(len(e.ids) for e in encodings)
            self.max_tokens_seen=max(self.max_tokens_seen,longest)
            if longest>self.manifest['max_tokens']:raise ValueError('Input exceeds8192 tokens; no silent truncation')
            self.tokenizer.enable_padding(pad_id=1,pad_token='<pad>')
            encoded=self.tokenizer.encode_batch(texts,add_special_tokens=True)
        data={'input_ids':np.asarray([e.ids for e in encoded],dtype=np.int64),
              'attention_mask':np.asarray([e.attention_mask for e in encoded],dtype=np.int64)}
        if 'token_type_ids' in self.input_names:data['token_type_ids']=np.zeros_like(data['input_ids'])
        if set(data)!=self.input_names:raise ValueError('Unexpected embedding inputs')
        result=self.session.run([self.output_name],data)[0]
        vectors=result[:,0,:] if result.ndim==3 else result
        if vectors.shape!=(len(texts),1024):raise ValueError('Unexpected embedding dimensions')
        norms=np.linalg.norm(vectors,axis=1,keepdims=True)
        if not np.isfinite(vectors).all() or (norms<=0).any():raise ValueError('Invalid semantic vector')
        self.inference_sequences+=len(texts)
        return (vectors/norms).astype(np.float64).tolist()

    def embed_many(self,texts):
        result=[None]*len(texts);pending={};started=time.monotonic()
        for i,text in enumerate(texts):
            path=self._cache_path(text)
            if path.exists():
                value=read_json(path)
                if value.get('revision')!=self.revision or value.get('text_sha256')!=sha256(text.encode()).hexdigest():
                    raise ValueError('Embedding cache identity mismatch')
                vector=value['vector']
                if (len(vector)!=1024 or not all(type(v) in (int,float) and math.isfinite(v) for v in vector)
                        or not math.isclose(sum(v*v for v in vector),1.,abs_tol=1e-4)):
                    raise ValueError('Embedding cache vector invalid')
                result[i]=vector;self.cache_hits+=1
            else:pending.setdefault(text,[]).append(i)
        cached=sum(v is not None for v in result)
        pending=sorted(pending.items(),key=lambda item:len(item[0]))
        print(json.dumps({'event':'embedding_cache','total':len(texts),'cached':cached,'pending_unique_texts':len(pending)}),flush=True)
        completed=cached
        batches=[pending[start:start+self.batch_size] for start in range(0,len(pending),self.batch_size)]
        workers=getattr(self,'workers',1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            iterator=iter(batches);waiting=deque()
            def submit_one():
                batch=next(iterator,None)
                if batch is not None:waiting.append((batch,pool.submit(self._infer,[text for text,_ in batch])))
            for _ in range(workers):submit_one()
            done=0
            while waiting:
                if getattr(self,'stop_file',None) and Path(self.stop_file).exists():
                    raise InterruptedError('Operator stopped local embedding')
                batch,future=waiting.popleft();vectors=future.result()
                for (text,indices),vector in zip(batch,vectors):
                    for i in indices:result[i]=vector
                    completed+=len(indices);path=self._cache_path(text)
                    write_json(path,dict(model_id=self.model_id,revision=self.revision,text_sha256=sha256(text.encode()).hexdigest(),vector=vector))
                done+=len(batch)
                if done%20==0 or done==len(pending):
                    status=dict(event='embedding_progress',completed=completed,new_unique_texts=done,cached=cached,total=len(texts),seconds=round(time.monotonic()-started,2))
                    write_json(self.cache/'progress.json',status);print(json.dumps(status),flush=True)
                submit_one()
        return result

    def embed(self,text):return self.embed_many([text])[0]

    def embed_query(self,text):
        # Do not give the second retrieval variant an artificial query-cache speedup.
        self.query_inferences+=1
        return self._infer([text])[0]
