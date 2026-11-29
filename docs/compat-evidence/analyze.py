import json, os, re, subprocess
tags=[l.strip() for l in open("tags.txt") if l.strip()]
def rd(t,p):
    f=f"dump/{t}/{p}"
    return open(f).read() if os.path.exists(f) else None
def tree(t): return json.load(open(f"dump/{t}.tree.json"))
def date(t):
    return subprocess.run(["git","-C","repo","log","-1","--format=%ad","--date=short",t],capture_output=True,text=True).stdout.strip()
def routefiles(t, sub):
    """concatenate text of REST handler files matching sub in path"""
    out=""
    for f in tree(t):
        if ("apps/web/app/api/v1/" in f or f.startswith("packages/api/")) and sub in f and f.endswith(".ts"):
            x=rd(t,f)
            if x: out+=f"\n// {f}\n"+x
    return out
rows=[]
for t in tags:
    d={}
    files=tree(t)
    # spec
    spec=None
    for p in ("packages/open-api/karakeep-openapi-spec.json","packages/open-api/hoarder-openapi-spec.json"):
        x=rd(t,p)
        if x: spec=json.loads(x); d["spec"]=True
    paths=spec["paths"] if spec else {}
    # parser
    P=rd(t,"packages/shared/searchQueryParser.ts") or ""
    d["parser"]=bool(P)
    d["q:is:fav"]='case "fav"' in P
    d["q:is:archived"]='case "archived"' in P
    d["q:is:link/text/media"]=all(x in P for x in ('case "link"','case "text"','case "media"'))
    d["q:#tag"]='case "#"' in P or "TokenType.Hash" in P
    d["q:list:"]='"list:"' in P
    d["q:feed:"]='"feed:"' in P and "rssFeedName" in P
    d["q:source:"]='"source:"' in P
    d["q:after:"]='"after:"' in P
    d["q:before:"]='"before:"' in P
    d["q:age:"]='"age:"' in P
    d["neg:!"]="Exclamation" in P or 'str("!")' in P
    d["neg:-"]='str("-")' in P or "TokenType.Minus" in P
    # REST
    allrest="\n".join(rd(t,f) or "" for f in files if (f.startswith("packages/api/routes/") or "apps/web/app/api/v1/" in f) and f.endswith(".ts") and rd(t,f))
    d["rest:feeds"]=any(f.endswith("routes/feeds.ts") or "/api/v1/feeds/route.ts" in f for f in files)
    d["rest:search"]=any("/api/v1/bookmarks/search/route.ts" in f for f in files) or '"/search"' in (rd(t,"packages/api/routes/bookmarks.ts") or "")
    d["rest:users/me"]=any("/api/v1/users/me/route.ts" in f for f in files) or '"/me"' in (rd(t,"packages/api/routes/users.ts") or "")
    d["rest:assets/id"]=any("/api/v1/assets/" in f for f in files) or "assets.ts" in " ".join(files) and os.path.exists(f"dump/{t}/packages/api/routes/assets.ts")
    d["rest:signed-url"]="signed-url" in allrest
    d["rest:lists/id/bookmarks"]=any("lists/[listId]/bookmarks/route.ts" in f for f in files) or '"/:listId/bookmarks"' in (rd(t,"packages/api/routes/lists.ts") or "")
    d["rest:tags/id/bookmarks"]=any("tags/[tagId]/bookmarks/route.ts" in f for f in files) or '"/:tagId/bookmarks"' in (rd(t,"packages/api/routes/tags.ts") or "")
    d["rest:lists"]=any(f.endswith("api/v1/lists/route.ts") for f in files) or os.path.exists(f"dump/{t}/packages/api/routes/lists.ts")
    d["rest:tags"]=any(f.endswith("api/v1/tags/route.ts") for f in files) or os.path.exists(f"dump/{t}/packages/api/routes/tags.ts")
    # bookmarks listing params
    B=(rd(t,"apps/web/app/api/v1/bookmarks/route.ts") or "")+(rd(t,"packages/api/routes/bookmarks.ts") or "")
    U=(rd(t,"apps/web/app/api/v1/utils/types.ts") or "")+(rd(t,"packages/api/utils/types.ts") or "")
    d["p:favourited"]="favourited" in B
    d["p:archived"]="archived" in B
    d["p:includeContent"]="includeContent" in B+U
    d["p:sortOrder"]="sortOrder" in B+U
    d["p:limit"]="limit" in (rd(t,"apps/web/app/api/v1/utils/pagination.ts") or "")+(rd(t,"packages/api/utils/pagination.ts") or "")
    S=(rd(t,"apps/web/app/api/v1/bookmarks/search/route.ts") or "")+ (rd(t,"packages/api/routes/bookmarks.ts") or "")
    d["p:search:sortOrder"]=("sortOrder" in S) if d["rest:search"] else None
    d["p:search:includeContent"]=("includeContent" in S) if d["rest:search"] else None
    d["p:search:cursor"]=("cursor" in S) if d["rest:search"] else None
    # types
    T=rd(t,"packages/shared/types/bookmarks.ts") or ""
    d["f:source"]="zBookmarkSourceSchema" in T and '"rss"' in T
    d["f:summary"]="summary:" in T
    d["f:note"]="note:" in T
    d["f:assets[]"]="zAssetSchema" in T
    d["f:bannerImage"]='"bannerImage"' in T
    d["f:link.description"]="description:" in T
    d["f:link.imageAssetId"]="imageAssetId" in T
    d["f:link.favicon"]="favicon" in T
    d["f:asset.fileName"]="fileName" in T
    d["f:asset.assetType"]='assetType: z.enum(["image", "pdf"])' in T
    d["f:content.unknown"]='BookmarkTypes.UNKNOWN' in T
    # scopes
    A=rd(t,"packages/shared/types/apiKeys.ts") or ""
    d["scopes"]=bool(A)
    d["scope:feeds"]='"feeds"' in A
    d["scope:users"]='"users"' in A
    # tags list pagination
    G=rd(t,"packages/shared/types/tags.ts") or ""
    d["tags:limit/nextCursor"]="MAX_NUM_TAGS_PER_PAGE" in G
    # spec-level
    if spec:
        d["s:/feeds"]="/feeds" in paths
        d["s:/bookmarks/search"]="/bookmarks/search" in paths
        d["s:/assets/{id}"]="/assets/{assetId}" in paths
        d["s:/users/me"]="/users/me" in paths
        d["s:/lists/{id}/bookmarks"]="/lists/{listId}/bookmarks" in paths
        d["s:/tags/{id}/bookmarks"]="/tags/{tagId}/bookmarks" in paths
        d["s:signed-url"]="/assets/{assetId}/signed-url" in paths
        gp=lambda p:[x["name"] for x in paths.get(p,{}).get("get",{}).get("parameters",[]) if "name" in x]
        d["s:GET /bookmarks params"]=",".join(gp("/bookmarks"))
        d["s:GET /bookmarks/search params"]=",".join(gp("/bookmarks/search"))
        bm=spec["components"]["schemas"].get("Bookmark",{}).get("properties",{})
        d["s:Bookmark.source"]=("source" in bm) and ("rss" in json.dumps(bm.get("source")))
    rows.append((t,date(t),d))
json.dump(rows,open("rows.json","w"),indent=1)
# print per-feature earliest tag where it holds continuously through latest
keys=[]
for _,_,d in rows:
    for k in d:
        if k not in keys: keys.append(k)
rev=list(reversed(rows))
print(f"{'check':34} earliest-continuous-from")
for k in keys:
    first=None
    for t,dt,d in rev:  # newest -> oldest
        v=d.get(k)
        if isinstance(v,str):  # param lists
            first=(t,dt) if v else first
            if not v: break
            continue
        if v:
            first=(t,dt)
        else:
            break
    print(f"{k:34} {first}")
