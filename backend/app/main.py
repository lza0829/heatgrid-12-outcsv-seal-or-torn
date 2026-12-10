"""
热格控制面：只回 title/summary/lines/table/report/ok，禁止把原始结构包甩给页面。
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from harness import suite

app = FastAPI(title="热格", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 除页面常规字段外，封口听边页需要对外交出可核结果块：
# seal=当前听边、掐断两笔与封口对照的裁决矩阵；face=换面后的身份。
_EXTRA_KEYS = ("seal", "face", "seal_face", "out_seal", "seal_readable", "fixture")


def ui_only(payload: dict) -> dict:
    out: dict[str, Any] = {
        "title": payload.get("title") or "",
        "summary": payload.get("summary") or "",
        "lines": list(payload.get("lines") or []),
    }
    if payload.get("table") is not None:
        out["table"] = payload["table"]
    if payload.get("report"):
        out["report"] = payload["report"]
    if "ok" in payload:
        out["ok"] = bool(payload["ok"])
    for key in _EXTRA_KEYS:
        if payload.get(key) is not None:
            out[key] = payload[key]
    return out


class SealFaceBody(BaseModel):
    face: str


class ProfileBody(BaseModel):
    fixture: str | None = None


@app.get("/api/health")
def health():
    return ui_only(
        {
            "title": "健康",
            "summary": "热格控制面可用",
            "lines": ["二维热传导格网观测就绪"],
            "ok": True,
        }
    )


@app.get("/api/grid")
def api_grid():
    return ui_only(suite.catalog_view())


@app.post("/api/profile")
def api_profile(body: ProfileBody | None = None):
    """截面读数：默认读根基准；可选 fixture=out_cut_front/out_cut_back 当场推进半截样张，
    让截面页亲眼核验“半截是否成品”与听边同档。"""
    fixture = body.fixture.strip() if body and body.fixture else None
    return ui_only(suite.run_solve(fixture=fixture))


@app.get("/api/error")
def api_error():
    return ui_only(suite.error_view())


@app.get("/api/boundary")
def api_boundary():
    return ui_only(suite.boundary_view())


@app.get("/api/sources")
def api_sources():
    return ui_only(suite.sources_view())


@app.post("/api/memory")
def api_memory():
    return ui_only(suite.asan_view())


@app.post("/api/suite")
def api_suite():
    return ui_only(suite.suite_view())


@app.post("/api/dual")
def api_dual():
    return ui_only(suite.dual_slot_view())


@app.get("/api/seal")
def api_seal_get():
    """封口听边现状：当前面 + 掐断两笔/封口对照的截面判定与帽内、并表灯矩阵（不换面）。"""
    return ui_only(suite.out_seal_view())


@app.post("/api/seal")
def api_seal_set(body: SealFaceBody):
    """封口听边换面：持久化 out_sealed(半截非法)/out_torn_ok(前缀可读)，两笔可读性与灯随之对调。"""
    return ui_only(suite.set_seal_face_view(body.face))


@app.post("/api/seal-face")
def api_seal_face(body: SealFaceBody):
    return ui_only(suite.set_seal_face_view(body.face))


@app.post("/api/batch")
def api_batch():
    return ui_only(suite.batch_fields_view())


@app.get("/api/guide")
def api_guide():
    return ui_only(suite.guide_view())
