"""Bounded OpenAI-compatible SSE assembly with final usage and DONE checks."""
import json


def assemble_sse(response,parse_json,observe,*,max_bytes=4*1024*1024):
    size=0;wire=[];data=[];content=[];model=None;usage=None;finish=None;done=False;chunks=0
    def event():
        nonlocal model,usage,finish,done,chunks
        if not data:return
        payload='\n'.join(data);data.clear()
        if payload=='[DONE]':done=True;return
        value=parse_json(payload)
        if not isinstance(value,dict) or 'error' in value:raise ValueError('Stream error event')
        chunks+=1
        declared=value.get('model')
        if declared is not None:
            if not isinstance(declared,str) or (model is not None and model!=declared):raise ValueError('Inconsistent stream model')
            model=declared
        current=value.get('usage')
        if current is not None:
            if usage is not None and usage!=current:raise ValueError('Conflicting stream usage')
            usage=current
        choices=value.get('choices',[])
        if not isinstance(choices,list) or len(choices)>1:raise ValueError('Unsupported stream choices')
        if choices:
            choice=choices[0]
            if not isinstance(choice,dict) or choice.get('index',0)!=0:raise ValueError('Invalid stream choice')
            delta=choice.get('delta',{})
            if not isinstance(delta,dict) or delta.get('tool_calls') or delta.get('function_call'):
                raise ValueError('Unsupported stream delta')
            text=delta.get('content')
            if text is not None:
                if not isinstance(text,str):raise ValueError('Nontext stream content')
                if finish is not None and text:raise ValueError('Content after stream finish')
                content.append(text)
            reason=choice.get('finish_reason')
            if reason is not None:
                if finish is not None and finish!=reason:raise ValueError('Conflicting stream finish')
                finish=reason
        observe(''.join(wire),''.join(content),chunks)
    while not done:
        line=response.readline(65537)
        if not line:
            if data:event()
            break
        if not isinstance(line,bytes) or len(line)>65536:raise ValueError('Oversized SSE line')
        size+=len(line)
        if size>max_bytes:raise ValueError('Oversized SSE response')
        wire.append(line.decode('utf-8',errors='strict'))
        observe(''.join(wire),''.join(content),chunks)
        text=wire[-1].rstrip('\r\n')
        if not text:event()
        elif text.startswith('data:'):data.append(text[5:].removeprefix(' '))
        elif text.startswith(':') or text.startswith(('event:','id:','retry:')):continue
        else:raise ValueError('Unsupported SSE framing')
    if not done:raise ValueError('Stream ended before DONE')
    if model is None or finish is None:raise ValueError('Stream missing model/finish')
    return {'model':model,'usage':usage if usage is not None else {},
            'choices':[{'finish_reason':finish,'message':{'content':''.join(content)}}]}
