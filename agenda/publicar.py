#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Roda no GitHub Actions a cada 5 min. Publica no Instagram os posts da fila cujo horário chegou.

Regras:
- Só publica se o horário chegou e o atraso é de no máximo MAX_ATRASO_MIN (nunca posta muito fora do horário).
- Cada post é marcado em publicados.json ANTES de publicar, então nunca é tentado 2 vezes (sem post duplicado).
- Se falhar ou passar do horário, sai com erro: o GitHub manda e-mail avisando.
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TOKEN = os.environ["IG_TOKEN"]
IG_USER = "17841401222638570"
API = "https://graph.facebook.com/v21.0"
MAX_ATRASO_MIN = 90
BRT = timezone(timedelta(hours=-3))
AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)


def log(m):
    print(f"[{datetime.now(BRT):%Y-%m-%d %H:%M:%S}] {m}", flush=True)


def call(path, params, tries=4):
    data = urllib.parse.urlencode(dict(params, access_token=TOKEN)).encode()
    last = None
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{API}/{path}", data=data), timeout=120) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa
            last = e
            body = e.read().decode() if hasattr(e, "read") else ""
            log(f"tentativa {attempt + 1}/{tries} falhou: {e} {body[:300]}")
            time.sleep(30)
    raise last


def get(path, params):
    qs = urllib.parse.urlencode(dict(params, access_token=TOKEN))
    with urllib.request.urlopen(f"{API}/{path}?{qs}", timeout=60) as r:
        return json.loads(r.read().decode())


def wait_finished(cid, tries=60):
    for _ in range(tries):
        st = get(cid, {"fields": "status_code"}).get("status_code")
        if st == "FINISHED":
            return
        if st == "ERROR":
            raise RuntimeError(f"container {cid} com ERROR")
        time.sleep(10)
    raise RuntimeError(f"container {cid} não ficou pronto")


def publicar(cfg):
    if cfg["type"] == "reels":
        c = call(f"{IG_USER}/media", {"media_type": "REELS", "video_url": cfg["video_url"],
                                       "caption": cfg["caption"], "share_to_feed": "true"})
        wait_finished(c["id"], tries=120)
    elif cfg["type"] == "image":
        c = call(f"{IG_USER}/media", {"image_url": cfg["images"][0], "caption": cfg["caption"]})
        wait_finished(c["id"])
    else:
        kids = [call(f"{IG_USER}/media", {"image_url": u, "is_carousel_item": "true"})["id"] for u in cfg["images"]]
        for k in kids:
            wait_finished(k)
        c = call(f"{IG_USER}/media", {"media_type": "CAROUSEL", "children": ",".join(kids), "caption": cfg["caption"]})
        wait_finished(c["id"])
    return call(f"{IG_USER}/media_publish", {"creation_id": c["id"]})["id"]


def main():
    fila = json.load(open(f"{AQUI}/fila.json"))
    pub_path = f"{AQUI}/publicados.json"
    feitos = json.load(open(pub_path))
    agora = datetime.now(BRT)
    erro = False
    pendentes = [p for p in fila if p["id"] not in feitos]
    if any(agora >= datetime.fromisoformat(p["quando"]) - timedelta(minutes=30) for p in pendentes) \
            or os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        log("conta: @" + get(IG_USER, {"fields": "username"})["username"] + " (token ok)")
    for p in fila:
        if p["id"] in feitos:
            continue
        quando = datetime.fromisoformat(p["quando"])
        if agora < quando:
            continue
        atraso = (agora - quando).total_seconds() / 60
        if atraso > MAX_ATRASO_MIN:
            feitos[p["id"]] = {"status": "PERDIDO (não publicado, passou do horário)", "em": agora.isoformat()}
            log(f"{p['id']}: passou {atraso:.0f} min do horário, NÃO publicado")
            erro = True
            continue
        feitos[p["id"]] = {"status": "tentando", "em": agora.isoformat()}
        json.dump(feitos, open(pub_path, "w"), ensure_ascii=False, indent=1)
        try:
            mid = publicar(json.load(open(os.path.join(RAIZ, p["config"]))))
            feitos[p["id"]] = {"status": "PUBLICADO", "media_id": mid, "em": datetime.now(BRT).isoformat()}
            log(f"{p['id']}: PUBLICADO media_id={mid}")
        except Exception as e:  # noqa
            feitos[p["id"]] = {"status": f"FALHOU: {e}", "em": datetime.now(BRT).isoformat()}
            log(f"{p['id']}: FALHOU {e}")
            erro = True
        json.dump(feitos, open(pub_path, "w"), ensure_ascii=False, indent=1)
    json.dump(feitos, open(pub_path, "w"), ensure_ascii=False, indent=1)
    sys.exit(1 if erro else 0)


if __name__ == "__main__":
    main()
