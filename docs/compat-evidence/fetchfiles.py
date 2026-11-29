import subprocess, json, sys, concurrent.futures as cf, os
REPO="repo"
tags=[l.strip() for l in open("tags.txt") if l.strip()]
def git(*a, check=False):
    r=subprocess.run(["git","-C",REPO,*a],capture_output=True)
    return r.stdout if r.returncode==0 else None
# candidate files per tag
def tree(t): 
    out=git("ls-tree","-r","--name-only",t) or b""
    return out.decode().splitlines()
def wanted(files):
    w=[]
    for f in files:
        if f in ("packages/open-api/karakeep-openapi-spec.json","packages/open-api/hoarder-openapi-spec.json",
                 "packages/shared/searchQueryParser.ts","packages/shared/types/bookmarks.ts","packages/shared/types/apiKeys.ts",
                 "packages/shared/types/tags.ts","packages/api/utils/types.ts","packages/api/utils/pagination.ts"): w.append(f)
        elif f.startswith("packages/api/routes/") and f.endswith(".ts") and f.count("/")==3: w.append(f)
        elif f.startswith("apps/web/app/api/v1/") and f.endswith("route.ts"): w.append(f)
        elif f in ("apps/web/app/api/v1/utils/types.ts","apps/web/app/api/v1/utils/pagination.ts"): w.append(f)
    return w
os.makedirs("dump",exist_ok=True)
def grab(t):
    files=tree(t)
    json.dump(files,open(f"dump/{t}.tree.json","w"))
    for f in wanted(files):
        out=git("show",f"{t}:{f}")
        if out is None: continue
        p=f"dump/{t}/{f}"
        os.makedirs(os.path.dirname(p),exist_ok=True)
        open(p,"wb").write(out)
    return t
with cf.ThreadPoolExecutor(8) as ex:
    for t in ex.map(grab,tags): print(t,end=" ",flush=True)
