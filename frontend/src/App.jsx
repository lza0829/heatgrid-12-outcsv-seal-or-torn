import React, { useCallback, useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.summary || data.detail || res.statusText);
  return data;
}

// 顶栏步骤条：命名刻意避开邻仓「一览/合取/对照/体检/说明」句式
const STEPS = [
  ["/", "场次装载"],
  ["/slice", "截面读数"],
  ["/cap", "帽内校核"],
  ["/walls", "边壁设定"],
  ["/spots", "热斑清单"],
  ["/seal", "封口听边"],
  ["/sanitize", "访存巡检"],
  ["/pass", "通关并表"],
  ["/howto", "使用须知"],
];

function Sheet({ title, data, err, busy, onRun, runLabel, onReload }) {
  const verdict =
    data?.ok === true ? "本项过关" : data?.ok === false ? "本项未过" : "";
  return (
    <article className="sheet">
      <div className="sheet-head">
        <h1>{data?.title || title}</h1>
        {verdict && (
          <span className={`verdict ${data.ok ? "pass" : "fail"}`}>{verdict}</span>
        )}
      </div>
      {err && <p className="fault">{err}</p>}
      <p className="lead">{data?.summary || (busy ? "正在取数…" : "尚未取数")}</p>
      {!!data?.lines?.length && (
        <ol className="facts">
          {data.lines.map((line, i) => (
            <li key={i}>
              <span className="idx">{String(i + 1).padStart(2, "0")}</span>
              <span>{line}</span>
            </li>
          ))}
        </ol>
      )}
      {data?.report && <div className="memo">{data.report}</div>}
      {data?.table?.headers && (
        <table className="grid-table">
          <thead>
            <tr>
              {data.table.headers.map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(data.table.rows || []).map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="actions">
        {onRun && (
          <button type="button" disabled={busy} onClick={onRun}>
            {busy ? "执行中…" : runLabel || "执行"}
          </button>
        )}
        {onReload && (
          <button type="button" className="ghost" disabled={busy} onClick={onReload}>
            {busy ? "读取中…" : "重新读取"}
          </button>
        )}
      </div>
    </article>
  );
}

function usePage(path, method = "GET") {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setBusy(true);
    setErr("");
    try {
      const d = await api(path, method === "POST" ? { method: "POST", body: "{}" } : undefined);
      setData(d);
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy(false);
    }
  }, [path, method]);
  useEffect(() => {
    if (method === "GET") load();
  }, [load, method]);
  return { data, err, busy, load };
}

function LoadPage() {
  const { data, err, busy, load } = usePage("/api/grid");
  return (
    <Sheet title="场次装载" data={data} err={err} busy={busy} onReload={load} />
  );
}

function SlicePage() {
  const { data, err, busy, load } = usePage("/api/profile", "POST");
  const [sampleBusy, setSampleBusy] = useState("");
  const [sample, setSample] = useState(null);
  const [sampleErr, setSampleErr] = useState("");

  const takeSample = useCallback(async (fixture) => {
    setSampleBusy(fixture);
    setSampleErr("");
    try {
      const d = await api("/api/profile", {
        method: "POST",
        body: JSON.stringify({ fixture }),
      });
      setSample(d);
    } catch (e) {
      setSampleErr(String(e.message || e));
    } finally {
      setSampleBusy("");
    }
  }, []);

  return (
    <>
      <Sheet
        title="截面读数"
        data={data}
        err={err || sampleErr}
        busy={busy}
        onRun={load}
        runLabel="推进并取样"
      />
      <article className="sheet">
        <div className="sheet-head">
          <h1>半截样张</h1>
          {sample && (
            <span className={`verdict ${sample.ok ? "pass" : "fail"}`}>
              {sample.seal_readable ? "可读·当截面" : "非成品·半截不作合法截面"}
            </span>
          )}
        </div>
        <p className="lead">
          前段（靠前掐断）与后段（靠后掐断）两笔：截面页对“半截是否成品”的判定须跟听边，
          且与帽内灯、并表过灭同一档。
        </p>
        <div className="actions">
          <button
            type="button"
            disabled={!!sampleBusy}
            onClick={() => takeSample("out_cut_front")}
          >
            {sampleBusy === "out_cut_front" ? "推进中…" : "取前段掐断样张"}
          </button>
          <button
            type="button"
            disabled={!!sampleBusy}
            onClick={() => takeSample("out_cut_back")}
          >
            {sampleBusy === "out_cut_back" ? "推进中…" : "取后段掐断样张"}
          </button>
        </div>
        {sample && (
          <>
            <p className="lead">{sample.summary}</p>
            {!!sample.lines?.length && (
              <ol className="facts">
                {sample.lines.map((line, i) => (
                  <li key={i}>
                    <span className="idx">{String(i + 1).padStart(2, "0")}</span>
                    <span>{line}</span>
                  </li>
                ))}
              </ol>
            )}
            {sample.table?.headers ? (
              <table className="grid-table">
                <thead>
                  <tr>
                    {sample.table.headers.map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {(sample.table.rows || []).map((row, i) => (
                    <tr key={i}>
                      {row.map((cell, j) => (
                        <td key={j}>{cell}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="memo">半截不作成品：本页不给半截样点表，避免拿半截充完成品。</p>
            )}
          </>
        )}
      </article>
    </>
  );
}

function CapPage() {
  const { data, err, busy, load } = usePage("/api/error");
  return <Sheet title="帽内校核" data={data} err={err} busy={busy} onReload={load} />;
}

function WallsPage() {
  const { data, err, busy, load } = usePage("/api/boundary");
  return <Sheet title="边壁设定" data={data} err={err} busy={busy} onReload={load} />;
}

function SpotsPage() {
  const { data, err, busy, load } = usePage("/api/sources");
  return <Sheet title="热斑清单" data={data} err={err} busy={busy} onReload={load} />;
}

function SanitizePage() {
  const { data, err, busy, load } = usePage("/api/memory", "POST");
  return (
    <Sheet
      title="访存巡检"
      data={data}
      err={err}
      busy={busy}
      onRun={load}
      runLabel="开检"
    />
  );
}

function SealPage() {
  const { data, err, busy, load } = usePage("/api/seal");
  const [switching, setSwitching] = useState(false);
  const [switchErr, setSwitchErr] = useState("");

  const flip = useCallback(
    async (face) => {
      setSwitching(true);
      setSwitchErr("");
      try {
        await api("/api/seal", { method: "POST", body: JSON.stringify({ face }) });
        await load();
      } catch (e) {
        setSwitchErr(String(e.message || e));
      } finally {
        setSwitching(false);
      }
    },
    [load]
  );

  const face = data?.seal?.face || data?.face;
  const isTorn = face === "out_torn_ok";
  const faceLabel = isTorn ? "前缀可读（out_torn_ok）" : "半截非法（out_sealed）";
  const otherFace = isTorn ? "out_sealed" : "out_torn_ok";
  const otherLabel = isTorn ? "半截非法" : "前缀可读";

  return (
    <article className="sheet">
      <div className="sheet-head">
        <h1>{data?.title || "封口听边"}</h1>
        {data && (
          <span className={`verdict ${data.ok ? "pass" : "fail"}`}>
            {data.ok ? "本项过关" : "本项未过"}
          </span>
        )}
      </div>
      {(err || switchErr) && <p className="fault">{err || switchErr}</p>}
      <p className="lead">{data?.summary || (busy ? "正在取数…" : "尚未取数")}</p>
      <p className="lead">
        当前听边：<strong>{faceLabel}</strong>
        {". "}
        {isTorn
          ? "已写出的前缀行可当合法截面，参与帽内与并表。"
          : "未封口表不得当合法截面，帽内与并表灭灯，截面页不拿半截充成品。"}
      </p>
      {!!data?.lines?.length && (
        <ol className="facts">
          {data.lines.map((line, i) => (
            <li key={i}>
              <span className="idx">{String(i + 1).padStart(2, "0")}</span>
              <span>{line}</span>
            </li>
          ))}
        </ol>
      )}
      {data?.report && <div className="memo">{data.report}</div>}
      {data?.table?.headers && (
        <table className="grid-table">
          <thead>
            <tr>
              {data.table.headers.map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(data.table.rows || []).map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="actions">
        <button
          type="button"
          disabled={busy || switching}
          onClick={() => flip(otherFace)}
        >
          {switching ? "换面中…" : `换面到 ${otherLabel}`}
        </button>
        <button type="button" className="ghost" disabled={busy || switching} onClick={load}>
          {busy ? "读取中…" : "重新读取"}
        </button>
      </div>
    </article>
  );
}

function PassPage() {
  const { data, err, busy, load } = usePage("/api/suite", "POST");
  return (
    <Sheet
      title="通关并表"
      data={data}
      err={err}
      busy={busy}
      onRun={load}
      runLabel="并表裁定"
    />
  );
}

function HowtoPage() {
  const { data, err, busy, load } = usePage("/api/guide");
  return <Sheet title="使用须知" data={data} err={err} busy={busy} onReload={load} />;
}

export default function App() {
  return (
    <div className="bench">
      <header className="mast">
        <div>
          <p className="mast-brand">热格</p>
          <p className="mast-note">二维热场有限差分工作台：装载场次、读截面、校误差帽，并做访存巡检。</p>
        </div>
        <div className="mast-meta">
          heat field desk
          <br />
          port 9900
        </div>
      </header>
      <nav className="steps">
        {STEPS.map(([to, label]) => (
          <NavLink key={to} to={to} end={to === "/"}>
            {label}
          </NavLink>
        ))}
      </nav>
      <main className="workspace">
        <Routes>
          <Route path="/" element={<LoadPage />} />
          <Route path="/slice" element={<SlicePage />} />
          <Route path="/cap" element={<CapPage />} />
          <Route path="/walls" element={<WallsPage />} />
          <Route path="/spots" element={<SpotsPage />} />
          <Route path="/seal" element={<SealPage />} />
          <Route path="/sanitize" element={<SanitizePage />} />
          <Route path="/pass" element={<PassPage />} />
          <Route path="/howto" element={<HowtoPage />} />
        </Routes>
      </main>
    </div>
  );
}
