from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Any

DEFAULT_DECISION_LOG_PATH = Path(__file__).resolve().parent.parent / "decision_log.json"

from .cli import HOME_LOCATION, build_default_profile
from .ingestion import JobIngestionOrchestrator
from .live_sources import fetch_live_jobs, latest_snapshot
from .pipeline import build_job_cards, matches_role_family, rank_jobs, sort_job_cards
from .source_registry import build_default_registry


def filter_jobs_for_display(jobs: list[dict[str, Any]], *, remote_only: bool = False, min_pay: int | None = None) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    for job in jobs:
        location = str(job.get("location") or "").lower()
        is_remote = bool(job.get("remote")) or "remote" in location or "distributed" in location
        if remote_only and not is_remote:
            continue
        filtered.append(job)
    return filtered


def filter_review_queue(queue: list[dict[str, Any]], *, view: str = "all") -> list[dict[str, Any]]:
    normalized_view = (view or "all").lower()
    if normalized_view == "all":
        return list(queue)
    if normalized_view == "approved":
        return [item for item in queue if str(item.get("status") or "").lower() == "approved"]
    if normalized_view == "rejected":
        return [item for item in queue if str(item.get("status") or "").lower() == "rejected"]
    if normalized_view == "to_apply":
        return [item for item in queue if str(item.get("status") or "").lower() == "to_apply"]
    if normalized_view == "shortlist":
        return [item for item in queue if str(item.get("status") or "").lower() == "shortlist"]
    if normalized_view == "worklist":
        return [
            item
            for item in queue
            if str(item.get("status") or "").lower() in {"to_apply", "shortlist"}
        ]
    if normalized_view == "pending":
        return [item for item in queue if str(item.get("status") or "").lower() in {"pending_approval", "ready"}]
    return list(queue)


def load_decision_log(path: str | Path = DEFAULT_DECISION_LOG_PATH) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.exists():
        return {"approved": [], "rejected": [], "pending": [], "to_apply": [], "shortlist": [], "audit": []}

    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"approved": [], "rejected": [], "pending": [], "to_apply": [], "shortlist": [], "audit": []}

    data = payload if isinstance(payload, dict) else {}
    return {
        "approved": [str(item) for item in data.get("approved", [])],
        "rejected": [str(item) for item in data.get("rejected", [])],
        "pending": [str(item) for item in data.get("pending", [])],
        "to_apply": [str(item) for item in data.get("to_apply", [])],
        "shortlist": [str(item) for item in data.get("shortlist", [])],
        "audit": [dict(item) for item in data.get("audit", []) if isinstance(item, dict)],
    }


def save_decision_log(path: str | Path, decisions: dict[str, Any]) -> None:
    file_path = Path(path)
    payload = {
        "approved": [str(item) for item in decisions.get("approved", [])],
        "rejected": [str(item) for item in decisions.get("rejected", [])],
        "pending": [str(item) for item in decisions.get("pending", [])],
        "to_apply": [str(item) for item in decisions.get("to_apply", [])],
        "shortlist": [str(item) for item in decisions.get("shortlist", [])],
        "audit": [dict(item) for item in decisions.get("audit", []) if isinstance(item, dict)],
    }
    file_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def demo_jobs() -> list[dict[str, Any]]:
    return [
        {
            "title": "Senior Microsoft 365 / Exchange Engineer",
            "company": "Northstar Financial",
            "location": "Remote",
            "remote": True,
            "salary": 118000,
            "seniority": "senior",
            "skills": ["exchange", "microsoft 365", "entra id", "identity", "powershell"],
            "description": "Lead hybrid Exchange migrations, Entra ID lifecycle changes, and Microsoft 365 modernization across a distributed enterprise environment.",
            "source": "greenhouse",
        },
        {
            "title": "Identity & Access Engineer",
            "company": "Crestline Health",
            "location": "Boulder, CO",
            "remote": False,
            "salary": 112000,
            "seniority": "senior",
            "skills": ["entra id", "identity", "microsoft 365", "active directory", "powershell"],
            "description": "Manage identity governance, Entra ID migrations, and Microsoft 365 access lifecycle automation for a healthcare environment.",
            "source": "lever",
        },
        {
            "title": "Systems Engineer",
            "company": "Indigo Systems",
            "location": "Remote",
            "remote": True,
            "salary": 98000,
            "seniority": "senior",
            "skills": ["windows server", "hyper-v", "active directory", "cloud"],
            "description": "Support enterprise systems, virtualization, and Windows server administration for a hybrid environment.",
            "source": "greenhouse",
        },
        {
            "title": "Azure Platform Engineer",
            "company": "Nimbus Cloud",
            "location": "Remote",
            "remote": True,
            "salary": 130000,
            "seniority": "senior",
            "skills": ["azure", "terraform", "kubernetes", "linux", "cloud"],
            "description": "Design and operate Azure-based workloads, infrastructure automation, and Kubernetes platform services.",
            "source": "linkedin",
        },
    ]


class JobDashboardApp:
    def __init__(self, root: tk.Tk | None = None) -> None:
        self.root = root or tk.Tk()
        self.root.title("Job Finder Agent")
        self.root.geometry("1280x760")
        self.root.minsize(1024, 640)
        self.root.configure(bg="#f3f4f6")

        self.profile = build_default_profile()
        snapshot = latest_snapshot()
        self.jobs = json.loads(snapshot.read_text(encoding="utf-8")).get("jobs", []) if snapshot else demo_jobs()
        self.cards: list[Any] = []
        self.selected_index = 0
        self.sort_var = tk.StringVar(value="score")
        self.salary_var = tk.IntVar(value=max(90000, (self.profile.salary_floor or 105000) - 15000))
        self.remote_only = tk.BooleanVar(value=False)
        self.seniority_var = tk.StringVar(value=self.profile.seniority or "senior")
        self.role_focus_var = tk.StringVar(value="systems")
        self.card_frames: list[tk.Frame] = []
        self.registry = build_default_registry()
        self.feed_label = tk.StringVar(value=f"Snapshot: {snapshot.name} ({len(self.jobs)} jobs)" if snapshot else "Demo feed")
        decision_log = load_decision_log(DEFAULT_DECISION_LOG_PATH)
        self.approved_jobs: set[str] = set(decision_log.get("approved", []))
        self.rejected_jobs: set[str] = set(decision_log.get("rejected", []))
        self.review_queue_view = tk.StringVar(value="all")
        self.review_queue_text: tk.Text | None = None
        self.to_apply_jobs: set[str] = set(decision_log.get("to_apply", []))
        self.shortlist_jobs: set[str] = set(decision_log.get("shortlist", []))

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=16)
        main.pack(fill="both", expand=True)

        topbar = ttk.Frame(main)
        topbar.pack(fill="x", pady=(0, 10))

        controls = ttk.LabelFrame(topbar, text="Job preferences", padding=10)
        controls.pack(fill="x")

        ttk.Label(controls, text="Sort jobs:", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w", padx=(0, 8))
        sort_values = ["score", "pay", "location", "company"]
        self.sort_combo = ttk.Combobox(
            controls,
            textvariable=self.sort_var,
            values=sort_values,
            state="readonly",
            width=16,
        )
        self.sort_combo.grid(row=0, column=1, sticky="w")
        self.sort_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh())

        ttk.Label(controls, text="Min pay:", font=("Segoe UI", 10, "bold")).grid(row=0, column=2, sticky="w", padx=(18, 6))
        self.salary_spin = ttk.Spinbox(controls, from_=80000, to=200000, increment=5000, textvariable=self.salary_var, width=10)
        self.salary_spin.grid(row=0, column=3, sticky="w")
        self.salary_spin.bind("<Return>", lambda _event: self.refresh())

        ttk.Label(controls, text="Role focus:", font=("Segoe UI", 10, "bold")).grid(row=0, column=4, sticky="w", padx=(18, 6))
        role_values = ["all", "m365", "identity", "systems", "cloud"]
        self.role_combo = ttk.Combobox(controls, textvariable=self.role_focus_var, values=role_values, state="readonly", width=14)
        self.role_combo.grid(row=0, column=5, sticky="w")
        self.role_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh())

        self.remote_check = ttk.Checkbutton(controls, text="Remote only", variable=self.remote_only, command=self.refresh)
        self.remote_check.grid(row=0, column=6, sticky="w", padx=(18, 0))

        self.fetch_button = ttk.Button(controls, text="Fetch live jobs", command=self.fetch_live_feed)
        self.fetch_button.grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Button(controls, text="Load latest snapshot", command=self.load_latest_snapshot).grid(row=1, column=1, sticky="w", pady=(8, 0))
        ttk.Button(controls, text="Load JSON feed", command=self.load_json_feed).grid(row=1, column=2, sticky="w", pady=(8, 0))
        ttk.Button(controls, text="Reset demo feed", command=self.reset_demo_feed).grid(row=1, column=3, sticky="w", pady=(8, 0))
        ttk.Label(controls, textvariable=self.feed_label, font=("Segoe UI", 9, "italic")).grid(row=1, column=4, columnspan=3, sticky="w", pady=(8, 0), padx=(8, 0))

        ttk.Label(controls, text="Seniority:", font=("Segoe UI", 10, "bold")).grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.seniority_combo = ttk.Combobox(
            controls,
            textvariable=self.seniority_var,
            values=["senior", "mid", "lead", "staff"],
            state="readonly",
            width=12,
        )
        self.seniority_combo.grid(row=2, column=1, sticky="w", pady=(8, 0))
        self.seniority_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh())

        source_info = ttk.LabelFrame(topbar, text="Source policy", padding=(10, 6))
        source_info.pack(fill="x", pady=(10, 0))
        source_lines = []
        for source in self.registry.enabled_sources():
            status = "approval required" if source.approval_required else "direct source"
            source_lines.append(f"• {source.name}: {status}")
        source_text = tk.Text(source_info, height=4, wrap="word", width=120, padx=8, pady=6, relief="solid", bd=1, bg="#ffffff")
        source_text.insert("1.0", "\n".join(source_lines))
        source_text.configure(state="disabled")
        source_text.pack(fill="x")

        review_info = ttk.LabelFrame(topbar, text="Review queue", padding=(10, 6))
        review_info.pack(fill="x", pady=(10, 0))

        review_controls = ttk.Frame(review_info)
        review_controls.pack(fill="x", pady=(0, 6))
        ttk.Label(review_controls, text="Queue view:", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.review_filter_combo = ttk.Combobox(
            review_controls,
            textvariable=self.review_queue_view,
            values=["all", "worklist", "approved", "rejected", "to_apply", "shortlist", "pending"],
            state="readonly",
            width=16,
        )
        self.review_filter_combo.pack(side="left", padx=(8, 0))
        self.review_filter_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh_review_queue())

        self.review_queue_text = tk.Text(review_info, height=5, wrap="word", width=120, padx=8, pady=6, relief="solid", bd=1, bg="#ffffff")
        self.review_queue_text.configure(state="disabled")
        self.review_queue_text.pack(fill="x")

        content = ttk.Frame(main)
        content.pack(fill="both", expand=True)

        left = ttk.Frame(content)
        left.pack(side="left", fill="y", padx=(0, 12))
        left.grid_columnconfigure(0, weight=1)

        self.list_canvas = tk.Canvas(left, width=420, height=650, bg="#f3f4f6", highlightthickness=0)
        self.list_canvas.pack(side="left", fill="both", expand=True)

        list_scroll = ttk.Scrollbar(left, orient="vertical", command=self.list_canvas.yview)
        list_scroll.pack(side="right", fill="y")

        self.list_canvas.configure(yscrollcommand=list_scroll.set)
        self.cards_container = ttk.Frame(self.list_canvas)
        self.list_canvas.create_window((0, 0), window=self.cards_container, anchor="nw", width=390)

        self.detail_panel = ttk.Frame(content, padding=14, width=620)
        self.detail_panel.pack(side="left", fill="both", expand=True)

    def _clear_cards(self) -> None:
        for widget in self.cards_container.winfo_children():
            widget.destroy()
        self.card_frames = []

    def _build_profile_from_controls(self):
        profile = build_default_profile()
        profile.salary_floor = self.salary_var.get()
        profile.seniority = self.seniority_var.get() or profile.seniority
        profile.preferred_locations = ["remote", HOME_LOCATION.lower()]
        if self.remote_only.get():
            profile.preferred_locations = ["remote"]
        if self.role_focus_var.get() == "identity":
            profile.target_roles = ["Identity Engineer", "Microsoft 365 Engineer", "Exchange Engineer"]
        elif self.role_focus_var.get() == "systems":
            profile.target_roles = ["Systems Engineer", "Messaging Engineer", "Exchange Engineer"]
        elif self.role_focus_var.get() == "m365":
            profile.target_roles = ["Microsoft 365 Engineer", "Exchange Engineer", "Identity Engineer"]
        elif self.role_focus_var.get() == "cloud":
            profile.target_roles = ["Cloud Engineer", "Platform Engineer", "Systems Engineer"]
        return profile

    def reset_demo_feed(self) -> None:
        self.jobs = demo_jobs()
        self.feed_label.set("Demo feed")
        self.refresh()

    def fetch_live_feed(self) -> None:
        self.fetch_button.state(["disabled"])
        self.feed_label.set("Fetching live jobs (JobSpy pauses between searches, this can take a few minutes)...")

        def worker() -> None:
            try:
                result = fetch_live_jobs()
            except Exception as error:
                self.root.after(0, lambda: self._finish_live_fetch(None, f"Live fetch failed: {error}"))
                return
            self.root.after(0, lambda: self._finish_live_fetch(result, None))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_live_fetch(self, result: Any, error: str | None) -> None:
        self.fetch_button.state(["!disabled"])
        if error or result is None:
            self.feed_label.set(error or "Live fetch failed")
            return
        self.jobs = result.jobs
        note = f" | {len(result.warnings)} warning(s): {result.warnings[0]}" if result.warnings else ""
        self.feed_label.set(f"Live: {len(result.jobs)} jobs ({result.snapshot_path.name}){note}")
        self.refresh()

    def load_latest_snapshot(self) -> None:
        snapshot = latest_snapshot()
        if not snapshot:
            self.feed_label.set("No live snapshot yet; use Fetch live jobs first.")
            return
        payload = json.loads(snapshot.read_text(encoding="utf-8"))
        self.jobs = payload.get("jobs", [])
        self.feed_label.set(f"Snapshot: {snapshot.name} ({len(self.jobs)} jobs)")
        self.refresh()

    def load_json_feed(self) -> None:
        path = filedialog.askopenfilename(
            title="Select jobs JSON",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            jobs = payload if isinstance(payload, list) else payload.get("jobs", [])
            if not isinstance(jobs, list):
                raise ValueError("The JSON file must contain a list of job objects or a jobs array.")
            self.jobs = jobs
            self.feed_label.set(Path(path).name)
            self.refresh()
        except Exception:
            self.feed_label.set("Load failed: invalid JSON")

    def _job_key(self, job: Any) -> str:
        if hasattr(job, "title") and hasattr(job, "company") and hasattr(job, "location"):
            identity = (job.title, job.company, job.location)
        else:
            identity = (job.get("title"), job.get("company"), job.get("location"))
        return "|".join(str(part or "").strip().lower() for part in identity)

    def _review_status_for_card(self, card: Any) -> str:
        key = self._job_key(card)
        if key in self.approved_jobs:
            return "approved"
        if key in self.rejected_jobs:
            return "rejected"
        if key in self.to_apply_jobs:
            return "to_apply"
        if key in self.shortlist_jobs:
            return "shortlist"

        source_name = str(card.source or "unknown").strip().lower()
        registry_entry = next((item for item in self.registry.enabled_sources() if item.name == source_name), None)
        if registry_entry and registry_entry.approval_required:
            return "pending_approval"
        return "ready"

    def _persist_decision_log(self) -> None:
        save_decision_log(
            DEFAULT_DECISION_LOG_PATH,
            {
                "approved": sorted(self.approved_jobs),
                "rejected": sorted(self.rejected_jobs),
                "pending": [],
                "to_apply": sorted(self.to_apply_jobs),
                "shortlist": sorted(self.shortlist_jobs),
                "audit": [],
            },
        )

    def _approve_selected_job(self) -> None:
        if not self.cards or self.selected_index < 0 or self.selected_index >= len(self.cards):
            return
        card = self.cards[self.selected_index]
        self.approved_jobs.add(self._job_key(card))
        self.rejected_jobs.discard(self._job_key(card))
        self._persist_decision_log()
        self.refresh()

    def _reject_selected_job(self) -> None:
        if not self.cards or self.selected_index < 0 or self.selected_index >= len(self.cards):
            return
        card = self.cards[self.selected_index]
        self.rejected_jobs.add(self._job_key(card))
        self.approved_jobs.discard(self._job_key(card))
        self.to_apply_jobs.discard(self._job_key(card))
        self._persist_decision_log()
        self.refresh()

    def _add_to_apply_selected_job(self) -> None:
        if not self.cards or self.selected_index < 0 or self.selected_index >= len(self.cards):
            return
        card = self.cards[self.selected_index]
        key = self._job_key(card)
        self.to_apply_jobs.add(key)
        self.approved_jobs.discard(key)
        self.rejected_jobs.discard(key)
        self._persist_decision_log()
        self.refresh()

    def refresh_review_queue(self) -> None:
        if self.review_queue_text is None:
            return

        queue = JobIngestionOrchestrator(self.registry).build_review_queue(self.jobs)
        for item in queue:
            key = "|".join(str(item.get(part) or "").strip().lower() for part in ("title", "company", "location"))
            if key in self.approved_jobs:
                item["status"] = "approved"
                item["approval_required"] = False
            elif key in self.rejected_jobs:
                item["status"] = "rejected"
                item["approval_required"] = False
            elif key in self.to_apply_jobs:
                item["status"] = "to_apply"
                item["approval_required"] = False
            elif key in self.shortlist_jobs:
                item["status"] = "shortlist"
                item["approval_required"] = False

        queue = filter_review_queue(queue, view=self.review_queue_view.get() or "all")

        self.review_queue_text.configure(state="normal")
        self.review_queue_text.delete("1.0", "end")

        if not queue:
            self.review_queue_text.insert("1.0", "No jobs in this review view.")
        else:
            lines = []
            for item in queue:
                status = str(item.get("status") or "ready").replace("_", " ").title()
                lines.append(f"• {item['title']} ({item['source']}) — {status}")
            self.review_queue_text.insert("1.0", "\n".join(lines))

        self.review_queue_text.configure(state="disabled")

    def _open_external_link(self) -> None:
        if not self.cards or self.selected_index < 0 or self.selected_index >= len(self.cards):
            return
        url = self.cards[self.selected_index].detail_panel.get("url") or self.cards[self.selected_index].detail_panel.get("link")
        if not url:
            return
        try:
            if sys.platform.startswith("darwin"):
                subprocess.run(["open", url], check=False)
            elif os.name == "nt":
                os.startfile(url)
            else:
                subprocess.run(["xdg-open", url], check=False)
        except Exception:
            pass

    def _copy_external_link(self) -> None:
        if not self.cards or self.selected_index < 0 or self.selected_index >= len(self.cards):
            return
        url = self.cards[self.selected_index].detail_panel.get("url") or self.cards[self.selected_index].detail_panel.get("link")
        if not url:
            return
        try:
            if sys.platform.startswith("darwin"):
                subprocess.run(["pbcopy"], input=url.encode("utf-8"), check=False)
            elif os.name == "nt":
                import win32clipboard
                win32clipboard.OpenClipboard()
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardText(url, win32clipboard.CF_UNICODETEXT)
                win32clipboard.CloseClipboard()
            else:
                subprocess.run(["xclip", "-selection", "clipboard"], input=url.encode("utf-8"), check=False)
        except Exception:
            pass

    def _add_to_shortlist_selected_job(self) -> None:
        if not self.cards or self.selected_index < 0 or self.selected_index >= len(self.cards):
            return
        card = self.cards[self.selected_index]
        key = self._job_key(card)
        self.shortlist_jobs.add(key)
        self._persist_decision_log()
        self.refresh()

    def _show_detail(self, index: int) -> None:
        if not self.cards or index < 0 or index >= len(self.cards):
            return

        card = self.cards[index]
        for widget in self.detail_panel.winfo_children():
            widget.destroy()

        ttk.Label(self.detail_panel, text=card.title, font=("Segoe UI", 18, "bold")).pack(anchor="w", pady=(0, 8))
        ttk.Label(self.detail_panel, text=f"{card.company} • {card.location}", font=("Segoe UI", 11)).pack(anchor="w")

        meta = ttk.Frame(self.detail_panel)
        meta.pack(fill="x", pady=(8, 12))
        ttk.Label(meta, text=f"Salary: ${card.salary:,}" if card.salary else "Salary: Not listed", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(meta, text=f"Remote: {'Yes' if card.remote else 'No'} | Seniority: {card.seniority or 'N/A'} | Source: {card.source}{' via ' + card.detail_panel['via'] if card.detail_panel.get('via') else ''}", font=("Segoe UI", 10)).pack(anchor="w", pady=(4, 0))
        ttk.Label(meta, text=f"Score: {card.score}/100", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(4, 0))

        review_status = self._review_status_for_card(card)
        ttk.Label(meta, text=f"Review status: {review_status.replace('_', ' ').title()}", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(4, 0))

        if review_status != "approved":
            ttk.Button(self.detail_panel, text="Approve this job", command=self._approve_selected_job).pack(anchor="w", pady=(0, 8))
        if review_status != "rejected":
            ttk.Button(self.detail_panel, text="Reject this job", command=self._reject_selected_job).pack(anchor="w", pady=(0, 8))
        if review_status != "to_apply":
            ttk.Button(self.detail_panel, text="Add to apply list", command=self._add_to_apply_selected_job).pack(anchor="w", pady=(0, 8))

        ttk.Label(self.detail_panel, text="Fit summary", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(10, 4))
        fit_text = tk.Text(self.detail_panel, height=3, wrap="word", padx=8, pady=8, relief="solid", bd=1, bg="#ffffff")
        fit_text.insert("1.0", card.fit_summary)
        fit_text.configure(state="disabled")
        fit_text.pack(fill="x", pady=(0, 8))

        if card.detail_panel.get("url"):
            ttk.Button(self.detail_panel, text="Open job listing", command=self._open_external_link).pack(anchor="w", pady=(0, 8))
            ttk.Button(self.detail_panel, text="Copy job link", command=self._copy_external_link).pack(anchor="w", pady=(0, 8))
        ttk.Button(self.detail_panel, text="Add to shortlist", command=self._add_to_shortlist_selected_job).pack(anchor="w", pady=(0, 8))

        ttk.Label(self.detail_panel, text="Why this match?", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(8, 4))
        reasons_text = tk.Text(self.detail_panel, height=8, wrap="word", padx=8, pady=8, relief="solid", bd=1, bg="#ffffff")
        for reason in card.reasons:
            reasons_text.insert("end", f"• {reason}\n")
        reasons_text.configure(state="disabled")
        reasons_text.pack(fill="both", expand=True, pady=(0, 10))

        ttk.Label(self.detail_panel, text="Full description", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(8, 4))
        desc_text = tk.Text(self.detail_panel, height=12, wrap="word", padx=8, pady=8, relief="solid", bd=1, bg="#ffffff")
        desc_text.insert("1.0", card.detail_panel.get("description") or "No description provided.")
        desc_text.configure(state="disabled")
        desc_text.pack(fill="both", expand=True)

    def _select_card(self, index: int) -> None:
        self.selected_index = index
        for i, frame in enumerate(self.card_frames):
            if i == index:
                frame.configure(bg="#dfe8ff", highlightbackground="#3763d9", highlightthickness=2)
            else:
                frame.configure(bg="#ffffff", highlightbackground="#dfe4ef", highlightthickness=1)
        self._show_detail(index)

    def refresh(self) -> None:
        self.profile = self._build_profile_from_controls()
        jobs = filter_jobs_for_display(
            list(self.jobs),
            remote_only=self.remote_only.get(),
            min_pay=self.salary_var.get() if self.salary_var.get() else None,
        )
        jobs = [job for job in jobs if matches_role_family(str(job.get("title") or ""), self.role_focus_var.get())]
        ranked = rank_jobs(jobs, self.profile)
        cards = build_job_cards(ranked)
        self.cards = sort_job_cards(cards, self.sort_var.get())
        self.refresh_review_queue()
        self._clear_cards()

        for index, card in enumerate(self.cards):
            frame = tk.Frame(self.cards_container, width=360, height=120, bg="#ffffff", bd=1, relief="solid", padx=12, pady=12, highlightbackground="#dfe4ef", highlightthickness=1)
            frame.pack(fill="x", padx=6, pady=6)
            frame.bind("<Button-1>", lambda event, idx=index: self._select_card(idx))
            frame.bind("<Enter>", lambda event, idx=index: self._select_card(idx))
            frame.configure(cursor="hand2")
            self.card_frames.append(frame)

            title = tk.Label(frame, text=card.title, font=("Segoe UI", 11, "bold"), bg="#ffffff", anchor="w")
            title.pack(anchor="w", fill="x")

            company_line = tk.Label(frame, text=f"{card.company} • {card.location}", bg="#ffffff", anchor="w")
            company_line.pack(anchor="w", fill="x")

            summary = tk.Label(frame, text=card.fit_summary, wraplength=300, justify="left", bg="#ffffff", anchor="w")
            summary.pack(anchor="w", fill="x", pady=(6, 0))

            footer = tk.Frame(frame, bg="#ffffff")
            footer.pack(fill="x", pady=(8, 0))
            tk.Label(footer, text=f"Score: {card.score}", bg="#ffffff", font=("Segoe UI", 9, "bold")).pack(side="left")
            tk.Label(footer, text=f"Pay: ${card.salary:,}" if card.salary else "Pay: N/A", bg="#ffffff").pack(side="left", padx=(16, 0))

        self.list_canvas.update_idletasks()
        self.list_canvas.config(scrollregion=self.list_canvas.bbox("all"))

        if self.cards:
            self._select_card(self.selected_index if self.selected_index < len(self.cards) else 0)
        else:
            for widget in self.detail_panel.winfo_children():
                widget.destroy()
            ttk.Label(self.detail_panel, text="No jobs to display.", font=("Segoe UI", 12)).pack(anchor="center", expand=True)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    app = JobDashboardApp()
    app.run()
