// Runs the agentcheck scan in the browser with Pyodide. The spec never leaves this computer.
importScripts("https://cdn.jsdelivr.net/pyodide/v0.27.2/full/pyodide.js");

// GitHub Pages hides files whose names start with "_", so __init__.py is written here instead.
const FILES = ["spec.py", "scan.py"];

const ready = (async () => {
  const py = await loadPyodide();
  await py.loadPackage("pyyaml");
  py.FS.mkdirTree("/home/pyodide/agentcheck");
  py.FS.writeFile("/home/pyodide/agentcheck/__init__.py", "");
  for (const f of FILES) {
    const r = await fetch("py/agentcheck/" + f);
    if (!r.ok) throw new Error("Could not load " + f);
    py.FS.writeFile("/home/pyodide/agentcheck/" + f, await r.text());
  }
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide')\nfrom agentcheck.scan import scan_text");
  postMessage({ type: "ready" });
  return py;
})();

ready.catch((e) => postMessage({ type: "failed", error: String(e && e.message || e) }));

onmessage = async (event) => {
  try {
    const py = await ready;
    py.globals.set("SPEC_TEXT", event.data.text);
    const out = py.runPython("scan_text(SPEC_TEXT)");
    py.globals.delete("SPEC_TEXT");
    postMessage({ type: "result", result: JSON.parse(out) });
  } catch (e) {
    postMessage({ type: "result", result: { error: "The scan failed: " + String(e && e.message || e).slice(-300) } });
  }
};
