// Job Finder Agent web dashboard.
// Zero-dependency Node server: serves the UI and shells out to the Python engine
// (job_finder_agent.api) for ranking, live fetches, and review decisions.
// Listens on 127.0.0.1 only; job and decision data never leave this machine.

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { dirname, extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const WEB_DIR = dirname(fileURLToPath(import.meta.url));
const PROJECT_ROOT = join(WEB_DIR, "..");
const PUBLIC_DIR = join(WEB_DIR, "public");
const HOST = "127.0.0.1";
const PORT = Number(process.env.PORT || 4317);

const PYTHON = [
  join(PROJECT_ROOT, ".venv", "Scripts", "python.exe"),
  join(PROJECT_ROOT, ".venv", "bin", "python"),
].find(existsSync) || "python";

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".svg": "image/svg+xml",
};

// Allowlists mirror the argparse choices in job_finder_agent/api.py.
const SORTS = new Set(["score", "pay", "location", "company"]);
const ROLES = new Set(["all", "systems", "m365", "identity", "cloud"]);
const SENIORITIES = new Set(["junior", "mid", "senior", "lead", "staff"]);
const ACTIONS = new Set(["approve", "reject", "to_apply", "shortlist", "clear"]);
const WORK_TYPES = new Set(["all", "remote", "onsite"]);
const RADII = new Set([10, 20, 30, 40, 50, 60, 70, 80, 90, 100]);
const ZIP = /^\d{5}$/;
const FEED = /^(latest|demo|jobs_\d{8}_\d{6}\.json)$/;

function runEngine(args, input = null) {
  return new Promise((resolve, reject) => {
    const child = spawn(PYTHON, ["-m", "job_finder_agent.api", ...args], {
      cwd: PROJECT_ROOT,
      env: { ...process.env, PYTHONIOENCODING: "utf-8" },
      windowsHide: true,
    });
    child.stdin.end(input === null ? "" : JSON.stringify(input));
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk) => (stdout += chunk));
    child.stderr.on("data", (chunk) => (stderr += chunk));
    child.on("error", reject);
    child.on("close", () => {
      const line = stdout.trim().split("\n").pop() || "";
      try {
        const payload = JSON.parse(line);
        if (payload.error) reject(new Error(payload.error));
        else resolve(payload);
      } catch {
        reject(new Error(stderr.trim().split("\n").pop() || "Engine returned no JSON"));
      }
    });
  });
}

// One live fetch at a time; the UI polls its status.
const fetchState = { running: false, startedAt: null, finishedAt: null, result: null, error: null };

function startFetch() {
  if (fetchState.running) return;
  Object.assign(fetchState, { running: true, startedAt: new Date().toISOString(), finishedAt: null, result: null, error: null });
  runEngine(["fetch"])
    .then((result) => (fetchState.result = result))
    .catch((error) => (fetchState.error = error.message))
    .finally(() => {
      fetchState.running = false;
      fetchState.finishedAt = new Date().toISOString();
    });
}

function sendJson(res, status, payload) {
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" });
  res.end(JSON.stringify(payload));
}

async function readBody(req, limit = 10_000) {
  let body = "";
  for await (const chunk of req) {
    body += chunk;
    if (body.length > limit) throw new Error("Request too large");
  }
  return body ? JSON.parse(body) : {};
}

// Only this dashboard may call the API: blocks other websites (and DNS-rebinding tricks)
// from reading jobs or changing settings through the browser.
function isTrustedRequest(req) {
  const allowedHosts = new Set([`${HOST}:${PORT}`, `localhost:${PORT}`]);
  if (!allowedHosts.has(req.headers.host)) return false;
  const origin = req.headers.origin;
  if (origin && !allowedHosts.has(origin.replace(/^https?:\/\//, ""))) return false;
  if (req.method !== "GET" && !(req.headers["content-type"] || "").startsWith("application/json")) return false;
  return true;
}

function rankArgs(query) {
  const args = ["rank"];
  const feed = query.get("feed") || "latest";
  if (!FEED.test(feed)) throw new Error("Invalid feed");
  args.push("--feed", feed);
  const sort = query.get("sort") || "score";
  if (SORTS.has(sort)) args.push("--sort", sort);
  const role = query.get("role") || "all";
  if (ROLES.has(role)) args.push("--role-focus", role);
  const seniority = query.get("seniority");
  if (SENIORITIES.has(seniority)) args.push("--seniority", seniority);
  const salary = Number.parseInt(query.get("salary") || "", 10);
  if (Number.isFinite(salary) && salary > 0 && salary < 1_000_000) args.push("--salary-floor", String(salary));
  const skills = query.get("skills");
  if (/^[0-4]$/.test(skills || "")) args.push("--min-skills", skills);
  const pay = query.get("pay");
  if (pay === "on" || pay === "off") args.push("--pay-filter", pay);
  const work = query.get("work") || "all";
  if (WORK_TYPES.has(work)) args.push("--work-type", work);
  return args;
}

async function handleApi(req, res, url) {
  if (!isTrustedRequest(req)) return sendJson(res, 403, { error: "Forbidden" });
  if (req.method === "GET" && url.pathname === "/api/jobs") return sendJson(res, 200, await runEngine(rankArgs(url.searchParams)));
  if (req.method === "GET" && url.pathname === "/api/settings") return sendJson(res, 200, await runEngine(["get-settings"]));
  if (req.method === "POST" && url.pathname === "/api/settings") {
    return sendJson(res, 200, await runEngine(["save-settings"], await readBody(req, 50_000)));
  }
  if (req.method === "GET" && url.pathname === "/api/snapshots") return sendJson(res, 200, await runEngine(["snapshots"]));
  if (req.method === "GET" && url.pathname === "/api/fetch") return sendJson(res, 200, fetchState);
  if (req.method === "POST" && url.pathname === "/api/fetch") {
    startFetch();
    return sendJson(res, 202, fetchState);
  }
  if (req.method === "POST" && url.pathname === "/api/area") {
    const { zip, radius } = await readBody(req);
    if (typeof zip !== "string" || !ZIP.test(zip) || !RADII.has(radius)) {
      return sendJson(res, 400, { error: "Enter a 5-digit ZIP and a radius from 10 to 100 miles" });
    }
    return sendJson(res, 200, await runEngine(["set-area", "--zip", zip, "--radius", String(radius)]));
  }
  if (req.method === "POST" && url.pathname === "/api/decision") {
    const { key, action } = await readBody(req);
    if (typeof key !== "string" || !key.trim() || key.length > 600 || !ACTIONS.has(action)) {
      return sendJson(res, 400, { error: "Invalid decision" });
    }
    return sendJson(res, 200, await runEngine(["decide", "--key", key, "--action", action]));
  }
  return sendJson(res, 404, { error: "Not found" });
}

async function serveStatic(res, pathname) {
  const relative = normalize(pathname === "/" ? "index.html" : pathname.slice(1));
  const filePath = join(PUBLIC_DIR, relative);
  if (!filePath.startsWith(PUBLIC_DIR) || !MIME[extname(filePath)]) {
    res.writeHead(404).end("Not found");
    return;
  }
  try {
    const content = await readFile(filePath);
    res.writeHead(200, { "Content-Type": MIME[extname(filePath)], "Cache-Control": "no-store" });
    res.end(content);
  } catch {
    res.writeHead(404).end("Not found");
  }
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, `http://${HOST}:${PORT}`);
  try {
    if (url.pathname.startsWith("/api/")) await handleApi(req, res, url);
    else await serveStatic(res, url.pathname);
  } catch (error) {
    sendJson(res, 500, { error: error.message });
  }
});

server.listen(PORT, HOST, () => {
  const address = `http://${HOST}:${PORT}`;
  console.log(`Job Finder Agent dashboard running at ${address}`);
  console.log(`Python engine: ${PYTHON}`);
  if (!process.argv.includes("--no-open")) {
    const opener = process.platform === "win32" ? ["cmd", ["/c", "start", "", address]]
      : process.platform === "darwin" ? ["open", [address]] : ["xdg-open", [address]];
    spawn(opener[0], opener[1], { stdio: "ignore", detached: true, windowsHide: true }).unref();
  }
});
