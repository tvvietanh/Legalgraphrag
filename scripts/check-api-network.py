"""Read-only DNS/TLS/catalog diagnosis; never sends a model POST."""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
import socket
import ssl
import sys
import time
from urllib.parse import urlsplit
from urllib.request import getproxies
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.agents.remote_model import configured_credentials,endpoint_credentials
from vnlegal.api_health import health_check
from vnlegal.remote_failures import failure_details


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--network',action='store_true');a=p.parse_args()
    if not a.network:print(json.dumps({'network_called':False,'generation_called':False,'next':'Add --network for DNS/TLS and read-only catalog checks.'}));return
    workspace=a.workspace.resolve();report={'generation_called':False,'proxy_types_present':sorted(getproxies())}
    with configured_credentials(workspace,{},'Others/config/xai247.credentials.local.json'):
        base,_=endpoint_credentials({});host=urlsplit(base).hostname;t=time.monotonic()
        try:
            ips=list(dict.fromkeys(e[4][0] for e in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)))
            report['dns']={'ok':True,'seconds':round(time.monotonic()-t,3),'addresses':ips}
            report['tls']=[]
            for ip in ips[:4]:
                t=time.monotonic();row={'ip':ip,'family':'ipv6' if ':' in ip else 'ipv4'}
                try:
                    with socket.create_connection((ip,443),timeout=4) as sock:
                        with ssl.create_default_context().wrap_socket(sock,server_hostname=host) as secure:
                            row.update(ok=True,tls_version=secure.version())
                except Exception as exc:row.update(ok=False,failure=failure_details(exc,'tls_probe'))
                row['seconds']=round(time.monotonic()-t,3);report['tls'].append(row)
        except Exception as exc:report['dns']={'ok':False,'failure':failure_details(exc,'dns_probe')}
        report['ipv4_catalog']=health_check({'timeout':10,'connection_family':'ipv4'},'gpt-6.1-sol')
    directory=workspace/'data/runs/kb-extraction-500-v001/network-diagnostics';directory.mkdir(parents=True,exist_ok=True)
    path=directory/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    path.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'report':str(path.relative_to(workspace)),**report}))


if __name__=='__main__':main()
