"""Serve the existing Django application over TLS on a single site."""
import argparse
import os
import ssl
import sys
import threading
import time
from pathlib import Path

from cheroot.ssl.builtin import BuiltinSSLAdapter
from cheroot.wsgi import Server

parser=argparse.ArgumentParser()
parser.add_argument("--data",required=True,type=Path)
parser.add_argument("--tls",required=True,type=Path)
parser.add_argument("--bind",required=True)
parser.add_argument("--port",type=int,default=443)
args=parser.parse_args()
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
os.environ["PAPER_LIBRARY_DATA"]=str(args.data.resolve())
from config.wsgi import application

server=Server((args.bind,args.port),application,numthreads=12,server_name="gareader.space")
server.max_request_body_size=405*1024*1024
server.max_request_header_size=64*1024
def tls_adapter():
    adapter=BuiltinSSLAdapter(str(args.tls/"fullchain.pem"),str(args.tls/"server.key"))
    adapter.context.minimum_version=ssl.TLSVersion.TLSv1_2
    return adapter

server.ssl_adapter=tls_adapter()
def renew():
    stamp=(args.tls/"fullchain.pem").stat().st_mtime_ns
    while True:
        time.sleep(15)
        try:
            current=(args.tls/"fullchain.pem").stat().st_mtime_ns
            if current!=stamp:
                server.ssl_adapter.context=tls_adapter().context
                stamp=current
        except (OSError,ssl.SSLError) as exc:
            print("Cannot reload TLS certificate:",type(exc).__name__,file=sys.stderr,flush=True)
threading.Thread(target=renew,daemon=True).start()
server.start()
