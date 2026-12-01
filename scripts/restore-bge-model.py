"""Download public pinned BGE assets explicitly; never starts inference or a service."""
import argparse
import json
from pathlib import Path
import sys
CODE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(CODE/'src'))
from vnlegal.onnx_embedding import download
from vnlegal.rag.storage import inside
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--workspace',type=Path,default=Path.cwd());a=p.parse_args();root=a.workspace.resolve()
metadata=inside(root,'data/receipts/Xenova-bge-m3-public-model-metadata.json')
print(json.dumps(download(inside(root,'data/models/bge-m3-xenova-int8-4de132583038'),json.loads(metadata.read_text())),indent=2))
