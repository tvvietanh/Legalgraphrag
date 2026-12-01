"""Local cache/inference-role tests without model downloads."""
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.onnx_embedding import OnnxBgeEmbedding,git_blob_digest,download
from vnlegal.rag.storage import write_json


class EmbeddingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.model=OnnxBgeEmbedding.__new__(OnnxBgeEmbedding)
        self.model.revision='fixture';self.model.cache=Path(self.tmp.name)
        self.model.batch_size=2;self.model.cache_hits=0;self.model.query_inferences=0;self.calls=[]
        def infer(texts):
            self.calls.extend(texts);return [[1.]+[0.]*1023 for _ in texts]
        self.model._infer=infer
    def test_identical_documents_are_computed_once_and_resume_from_cache(self):
        result=self.model.embed_many(['same','same','other'])
        self.assertEqual(len(result),3);self.assertEqual(len(self.calls),2)
        self.assertEqual(self.model.embed_many(['same','other']),result[:2])
        self.assertEqual(len(self.calls),2)
    def test_query_role_is_not_silently_served_from_document_cache(self):
        self.model.embed('same');self.model.embed_query('same');self.model.embed_query('same')
        self.assertEqual(len(self.calls),3);self.assertEqual(self.model.query_inferences,2)
    def test_changed_or_nonunit_cache_is_rejected_without_overwriting(self):
        path=self.model._cache_path('same')
        write_json(path,dict(revision='fixture',text_sha256=sha256(b'same').hexdigest(),vector=[1.]*1024))
        before=path.read_bytes()
        with self.assertRaises(ValueError):self.model.embed('same')
        self.assertEqual(path.read_bytes(),before);self.assertEqual(self.calls,[])
    def test_pin_and_git_blob_checks(self):
        self.assertEqual(git_blob_digest(b'hello\n'),'ce013625030ba8dba906f756967f9e9ca394464a')
        with self.assertRaises(ValueError):download(self.model.cache/'download',{'sha':'wrong'})
        self.assertFalse((self.model.cache/'download').exists())


if __name__=='__main__':unittest.main()
