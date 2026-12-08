"""Trusted local launcher paths only; never accepted from MCP tool arguments."""
import os,hashlib
from pathlib import Path

def houdini_installation():
 value=os.environ.get('HOUDINI_MCP_HFS')
 return Path(value) if value else Path(os.environ['ProgramFiles'])/'Side Effects Software'/'Houdini 17.5.460'

def codex_command():
 node=os.environ.get('HOUDINI_MCP_NODE')
 if not node:node=str(Path(os.environ['ProgramFiles'])/'nodejs'/'node.exe')
 script=os.environ.get('HOUDINI_MCP_CODEX_JS')
 if not script:script=str(Path(os.environ['APPDATA'])/'npm'/'node_modules'/'@openai'/'codex'/'bin'/'codex.js')
 return [node,script,'app-server','--stdio']

def file_fingerprint(path):
 path=Path(path)
 return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
