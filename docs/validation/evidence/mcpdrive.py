"""Drive `python -m neurons.mcp --brain DIR` over stdio JSON-RPC and print each call and reply."""
import json, subprocess, sys, os
class Mcp:
    def __init__(self, brain, root):
        env = dict(os.environ, PYTHONPATH=root)
        self.p = subprocess.Popen([sys.executable, "-m", "neurons.mcp", "--brain", brain], cwd=root, env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "val", "version": "0"}})
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"); self.p.stdin.flush()
    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())
    def tool(self, name, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": args})
        res = r.get("result", {}); txt = res.get("content", [{}])[0].get("text", "")
        try: body = json.loads(txt)
        except Exception: body = txt
        err = res.get("isError", False)
        print(f">>> {name} {json.dumps(args)}\n<<< {'ERROR ' if err else ''}{json.dumps(body)[:900]}\n")
        return body, err
    def close(self):
        self.p.stdin.close(); self.p.wait(10)
