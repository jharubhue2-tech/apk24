"""
Live24 Cloud Suite - PC Cloud Controller App
Controls your 24/7 Oracle Cloud Always Free (or any Linux) VPS from Windows PC:
- 1-Click SSH Deploy to Oracle Cloud VPS
- Chunked Recorded Video Upload to Cloud VPS (or Pull from Google Cloud Storage URL)
- Manage Facebook / YouTube / Instagram Stream Keys on VPS
- Start / Stop / Monitor Cloud 24/7 Stream -> then safely Shut Down your PC!
"""

from __future__ import annotations

import http.client
import json
import os
import re
import subprocess
import sys
import threading
import tkinter as tk
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

BASE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
CLIENT_CFG = BASE_DIR / "pc_cloud_client_config.json"

DEFAULT_VPS_URL = "https://8900-agrjnj7oo7irkeprjf2bxyklce.instabox.tech"
DEFAULT_VPS_TOKEN = "y3CbPQv-MM0V3XJFr5D5p4Js"
DEFAULT_SSH_HOST = "ssh.instabox.sh"
DEFAULT_SSH_PORT = "2222"
DEFAULT_SSH_USER = "ibssh_qiygnwso7xbtdexugwxk76425a"

BG = "#0d1117"
CARD = "#161b22"
CARD2 = "#1f2630"
FG = "#f0f6fc"
MUTED = "#8b949e"
BLUE = "#2f81f7"
GREEN = "#238636"
RED = "#da3633"
AMBER = "#d29922"

PRESETS = {
    "Facebook Live": "rtmps://live-api-s.facebook.com:443/rtmp/",
    "YouTube Live": "rtmp://a.rtmp.youtube.com/live2/",
    "Instagram Live": "rtmps://live-upload.instagram.com:443/rtmp/",
    "Twitch": "rtmp://live.twitch.tv/app/",
    "Kick": "rtmps://fa723fc1b171.global-contribute.live-video.net/app/",
    "Custom RTMP": "",
}


def fmt_uptime(s: int) -> str:
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


class CloudClient:
    def __init__(self, base_url: str = "", token: str = ""):
        self.base_url = base_url.strip().rstrip("/")
        self.token = token.strip()
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def configured(self) -> bool:
        return self.base_url.startswith(("http://", "https://"))

    def request(self, path: str, method: str = "GET", body: Optional[dict] = None, timeout: float = 5.0) -> dict:
        if not self.configured():
            raise RuntimeError("Enter VPS URL first (e.g. http://123.45.67.89:8900)")
        headers = {"X-Cloud-Token": self.token}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, method=method, headers=headers)
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                err = json.loads(exc.read().decode("utf-8"))
                if isinstance(err, dict) and err.get("error"):
                    raise RuntimeError(err["error"]) from exc
            except RuntimeError:
                raise
            except Exception:
                pass
            raise RuntimeError(f"HTTP {exc.code}: {exc.reason}") from exc

    def upload_file_chunked(
        self,
        file_path: str,
        optimize: bool,
        autostart: bool,
        on_progress,
        channel_id: str = "",
    ) -> dict:
        size = os.path.getsize(file_path)
        raw_name = Path(file_path).name
        fname = urllib.parse.quote(raw_name)
        chunk_size = 2 * 1024 * 1024  # 2 MB per chunk for reliable HTTPS upload

        sent = 0
        with open(file_path, "rb") as fh:
            while True:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                offset = sent
                url = f"{self.base_url}/api/upload_chunk?filename={fname}&offset={offset}"
                ok = False
                last_err = None
                for _attempt in range(3):
                    try:
                        req = urllib.request.Request(
                            url,
                            data=chunk,
                            method="POST",
                            headers={
                                "X-Cloud-Token": self.token,
                                "Content-Type": "application/octet-stream",
                                "Content-Length": str(len(chunk)),
                            },
                        )
                        with self._opener.open(req, timeout=60) as resp:
                            if resp.status < 400:
                                ok = True
                                break
                    except Exception as exc:
                        last_err = exc
                if not ok:
                    raise RuntimeError(f"Chunk upload failed at {offset}: {last_err}")
                sent += len(chunk)
                on_progress(sent, size)

        return self.request(
            "/api/upload_finish",
            method="POST",
            body={"filename": raw_name, "optimize": optimize, "autostart": autostart, "channel_id": channel_id},
            timeout=30.0,
        )


class CloudPCApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Live24 Cloud Controller (PC -> Oracle Free VPS 24/7)")
        self.root.geometry("980x730")
        self.root.minsize(880, 640)
        self.root.configure(bg=BG)

        self._closing = False
        self.connected = False
        self.client = CloudClient()
        self._load_client_cfg()
        self._apply_styles()
        self._build_ui()
        self._fill_client_fields()
        self.nb.select(self.t_multi)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(200, self._connect_vps_silent)
        self._poll_loop()

    def _load_client_cfg(self):
        self.saved = {
            "vps_url": DEFAULT_VPS_URL,
            "token": DEFAULT_VPS_TOKEN,
            "ssh_ip": DEFAULT_SSH_HOST,
            "ssh_port": DEFAULT_SSH_PORT,
            "ssh_user": DEFAULT_SSH_USER,
            "ssh_key": "",
        }
        if CLIENT_CFG.exists():
            try:
                loaded = json.loads(CLIENT_CFG.read_text(encoding="utf-8"))
                for k, v in loaded.items():
                    if v:
                        self.saved[k] = v
            except Exception:
                pass
        if "YOUR_VPS_IP" in self.saved.get("vps_url", ""):
            self.saved["vps_url"] = DEFAULT_VPS_URL
        if not self.saved.get("token"):
            self.saved["token"] = DEFAULT_VPS_TOKEN

    def _save_client_cfg(self):
        self.saved["vps_url"] = self.var_url.get().strip().rstrip("/") or DEFAULT_VPS_URL
        self.saved["token"] = self.var_tok.get().strip() or DEFAULT_VPS_TOKEN
        self.saved["ssh_ip"] = self.var_ssh_ip.get().strip() or DEFAULT_SSH_HOST
        self.saved["ssh_port"] = self.var_ssh_port.get().strip() or DEFAULT_SSH_PORT
        self.saved["ssh_user"] = self.var_ssh_user.get().strip() or DEFAULT_SSH_USER
        self.saved["ssh_key"] = self.var_ssh_key.get().strip()
        CLIENT_CFG.write_text(json.dumps(self.saved, indent=2), encoding="utf-8")
        self.client = CloudClient(self.saved["vps_url"], self.saved["token"])

    def _apply_styles(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=FG, fieldbackground=CARD2, bordercolor="#2b3340")
        s.configure("TFrame", background=BG)
        s.configure("TNotebook", background=BG, borderwidth=0)
        s.configure("TNotebook.Tab", background=CARD2, foreground=MUTED, padding=(12, 7), font=("Segoe UI", 9, "bold"))
        s.map("TNotebook.Tab", background=[("selected", BLUE)], foreground=[("selected", "#fff")])
        s.configure("TEntry", fieldbackground=CARD2, foreground=FG, insertcolor=FG, padding=5)
        s.configure("TCombobox", fieldbackground=CARD2, background=CARD2, foreground=FG, padding=4)
        s.configure("TCheckbutton", background=CARD2, foreground=FG)
        s.configure("Treeview", background=CARD2, fieldbackground=CARD2, foreground=FG, rowheight=25, borderwidth=0)
        s.configure("Treeview.Heading", background=CARD, foreground=MUTED, font=("Segoe UI", 9, "bold"))

    def _build_ui(self):
        top = tk.Frame(self.root, bg=CARD, padx=14, pady=10, highlightthickness=1, highlightbackground="#2b3340")
        top.pack(fill="x", padx=12, pady=(10, 8))

        left = tk.Frame(top, bg=CARD)
        left.pack(side="left")
        tk.Label(left, text="Live24 Cloud Controller", bg=CARD, fg=FG, font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(left, text="Control 24/7 Cloud VPS Stream — Shut down PC anytime, stream stays online!", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")

        right = tk.Frame(top, bg=CARD)
        right.pack(side="right")
        self.lbl_conn = tk.Label(right, text="OFFLINE", bg="#334155", fg=FG, font=("Segoe UI", 8, "bold"), padx=9, pady=5)
        self.lbl_conn.pack(side="left", padx=(0, 6))
        self.lbl_status = tk.Label(right, text="IDLE", bg="#263042", fg=FG, font=("Segoe UI", 9, "bold"), padx=10, pady=5)
        self.lbl_status.pack(side="left", padx=(0, 8))
        self.btn_start = tk.Button(right, text="▶ Start Cloud 24/7", bg=GREEN, fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=6, command=lambda: self._cloud_act("start"))
        self.btn_start.pack(side="left", padx=3)
        self.btn_stop = tk.Button(right, text="■ Stop", bg=RED, fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=6, command=lambda: self._cloud_act("stop"))
        self.btn_stop.pack(side="left", padx=3)
        tk.Button(right, text="↻ Restart", bg=BLUE, fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=6, command=lambda: self._cloud_act("restart")).pack(side="left", padx=3)

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.t_multi = ttk.Frame(self.nb)
        self.t_conn = ttk.Frame(self.nb)
        self.t_vid = ttk.Frame(self.nb)
        self.t_plat = ttk.Frame(self.nb)
        self.t_logs = ttk.Frame(self.nb)
        self.nb.add(self.t_multi, text="0. Multi-Channel (10+ Videos)")
        self.nb.add(self.t_vid, text="1. Upload Video / Library")
        self.nb.add(self.t_plat, text="2. Single Stream Keys")
        self.nb.add(self.t_logs, text="3. Cloud Status & Logs")
        self.nb.add(self.t_conn, text="4. VPS Connection / SSH")

        self._build_multi_tab()
        self._build_conn_tab()
        self._build_vid_tab()
        self._build_plat_tab()
        self._build_logs_tab()

        bot = tk.Frame(self.root, bg=CARD, padx=12, pady=8, highlightthickness=1, highlightbackground="#2b3340")
        bot.pack(fill="x", padx=12, pady=(0, 10))
        self.lbl_stats = tk.Label(bot, text="Uptime: 00:00:00  |  Bitrate: -  |  FPS: -  |  Reconnects: 0  |  VPS Free Disk: -", bg=CARD, fg=FG, font=("Consolas", 10))
        self.lbl_stats.pack(anchor="w")

    def _build_multi_tab(self):
        c = tk.Frame(self.t_multi, bg=CARD, padx=14, pady=12)
        c.pack(fill="both", expand=True, padx=4, pady=6)

        hdr = tk.Frame(c, bg=CARD)
        hdr.pack(fill="x", pady=(0, 8))
        tk.Label(
            hdr,
            text="Multi-Channel 24/7 Streams (Har Video Ko Alag Channel / Stream Key Par Chalayein)",
            bg=CARD, fg=FG, font=("Segoe UI", 10, "bold"),
        ).pack(side="left")
        self.lbl_mc_count = tk.Label(hdr, text="Active: 0 / 0", bg="#1e293b", fg="#4ade80", font=("Segoe UI", 9, "bold"), padx=10, pady=3)
        self.lbl_mc_count.pack(side="right")

        cols = ("name", "platform", "video", "key", "mode", "status", "uptime", "bitrate", "fps")
        self.tree_ch = ttk.Treeview(c, columns=cols, show="headings", height=10)
        for col, w, t in [
            ("name", 130, "Channel"),
            ("platform", 105, "Platform"),
            ("video", 180, "Assigned Video"),
            ("key", 160, "Stream Key (Masked)"),
            ("mode", 75, "Mode"),
            ("status", 85, "Status"),
            ("uptime", 75, "Uptime"),
            ("bitrate", 80, "Bitrate"),
            ("fps", 50, "FPS"),
        ]:
            self.tree_ch.heading(col, text=t)
            self.tree_ch.column(col, width=w, anchor="w")
        self.tree_ch.pack(fill="both", expand=True, pady=(0, 8))

        r1 = tk.Frame(c, bg=CARD)
        r1.pack(fill="x", pady=(0, 6))
        tk.Button(r1, text="+ Add Channel", bg=GREEN, fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=6, command=lambda: self._channel_dialog(None)).pack(side="left", padx=(0, 5))
        tk.Button(r1, text="Edit / Assign Video", bg=BLUE, fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=6, command=self._edit_selected_channel).pack(side="left", padx=5)
        tk.Button(r1, text="Upload Video -> Channel", bg="#0ea5e9", fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=6, command=self._upload_to_selected_channel).pack(side="left", padx=5)
        tk.Button(r1, text="▶ Start Selected", bg="#16a34a", fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=6, command=lambda: self._mc_selected("start")).pack(side="left", padx=5)
        tk.Button(r1, text="■ Stop Selected", bg=RED, fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=6, command=lambda: self._mc_selected("stop")).pack(side="left", padx=5)

        r2 = tk.Frame(c, bg=CARD)
        r2.pack(fill="x")
        tk.Button(r2, text="▶ Start ALL Channels", bg="#15803d", fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=6, command=lambda: self._mc_all("start_all")).pack(side="left", padx=(0, 6))
        tk.Button(r2, text="■ Stop ALL", bg="#b91c1c", fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=6, command=lambda: self._mc_all("stop_all")).pack(side="left", padx=6)
        tk.Button(r2, text="Re-Optimize Video (13500k CBR)", bg="#0284c7", fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=10, pady=6, command=self._reoptimize_selected_channel).pack(side="left", padx=6)
        tk.Button(r2, text="View Channel Logs", bg="#334155", fg="#fff", relief="flat", padx=10, pady=6, command=self._view_channel_logs).pack(side="left", padx=6)
        tk.Button(r2, text="Delete Channel", bg="#7f1d1d", fg="#fff", relief="flat", padx=10, pady=6, command=self._delete_selected_channel).pack(side="right")

        self.mc_prog = ttk.Progressbar(c, mode="determinate")
        self.mc_prog.pack(fill="x", pady=(8, 2))
        self.lbl_mc_up = tk.Label(
            c,
            text="Tip: Use 'copy' @ 13500k CBR (0% CPU). For YT Impressions: add 2+ videos (Playlist), 6-8h Fresh Restart, strong Title/Thumbnail & Persistent Key.",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 8),
        )
        self.lbl_mc_up.pack(anchor="w")

        self._mc_cache = []
        self._vps_videos_cache = []

    def _build_conn_tab(self):
        c = tk.Frame(self.t_conn, bg=CARD, padx=14, pady=12)
        c.pack(fill="both", expand=True, padx=4, pady=6)

        b1 = tk.Frame(c, bg=CARD2, padx=12, pady=10)
        b1.pack(fill="x", pady=(0, 10))
        tk.Label(b1, text="Connect to Your Running Cloud VPS", bg=CARD2, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.var_url = tk.StringVar()
        self.var_tok = tk.StringVar()
        g = tk.Frame(b1, bg=CARD2)
        g.pack(fill="x")
        g.columnconfigure(1, weight=1)
        tk.Label(g, text="VPS URL:", bg=CARD2, fg=MUTED, width=14, anchor="w").grid(row=0, column=0, pady=4)
        ttk.Entry(g, textvariable=self.var_url).grid(row=0, column=1, sticky="ew", pady=4)
        tk.Label(g, text="Access Token:", bg=CARD2, fg=MUTED, width=14, anchor="w").grid(row=1, column=0, pady=4)
        ttk.Entry(g, textvariable=self.var_tok, show="*").grid(row=1, column=1, sticky="ew", pady=4)
        tk.Button(b1, text="Connect & Sync Cloud VPS", bg=GREEN, fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=6, command=self._connect_vps).pack(anchor="w", pady=(8, 0))

        b2 = tk.Frame(c, bg=CARD2, padx=12, pady=10)
        b2.pack(fill="both", expand=True)
        tk.Label(b2, text="First Time? 1-Click Deploy to Oracle Cloud Always Free VPS (via SSH)", bg=CARD2, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.var_ssh_ip = tk.StringVar()
        self.var_ssh_port = tk.StringVar(value=DEFAULT_SSH_PORT)
        self.var_ssh_user = tk.StringVar(value=DEFAULT_SSH_USER)
        self.var_ssh_key = tk.StringVar()

        sg = tk.Frame(b2, bg=CARD2)
        sg.pack(fill="x")
        sg.columnconfigure(1, weight=1)
        tk.Label(sg, text="VPS SSH Host:", bg=CARD2, fg=MUTED, width=15, anchor="w").grid(row=0, column=0, pady=4)
        ttk.Entry(sg, textvariable=self.var_ssh_ip).grid(row=0, column=1, sticky="ew", pady=4)
        tk.Label(sg, text="SSH Port:", bg=CARD2, fg=MUTED, width=15, anchor="w").grid(row=1, column=0, pady=4)
        ttk.Entry(sg, textvariable=self.var_ssh_port).grid(row=1, column=1, sticky="ew", pady=4)
        tk.Label(sg, text="SSH Username:", bg=CARD2, fg=MUTED, width=15, anchor="w").grid(row=2, column=0, pady=4)
        ttk.Entry(sg, textvariable=self.var_ssh_user).grid(row=2, column=1, sticky="ew", pady=4)
        tk.Label(sg, text="SSH Key (optional):", bg=CARD2, fg=MUTED, width=15, anchor="w").grid(row=3, column=0, pady=4)
        kr = tk.Frame(sg, bg=CARD2)
        kr.grid(row=3, column=1, sticky="ew", pady=4)
        ttk.Entry(kr, textvariable=self.var_ssh_key).pack(side="left", fill="x", expand=True, padx=(0, 6))
        tk.Button(kr, text="Browse .key", bg=BLUE, fg="#fff", relief="flat", padx=8, pady=4, command=self._pick_ssh_key).pack(side="left")

        tk.Button(b2, text="Deploy Live24 Cloud Server to Oracle VPS", bg="#0ea5e9", fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=6, command=self._deploy_via_ssh).pack(anchor="w", pady=(8, 6))
        self.txt_deploy = tk.Text(b2, height=6, bg="#090c10", fg="#cbd5e1", font=("Consolas", 8), relief="flat")
        self.txt_deploy.pack(fill="both", expand=True)

    def _build_vid_tab(self):
        c = tk.Frame(self.t_vid, bg=CARD, padx=14, pady=12)
        c.pack(fill="both", expand=True, padx=4, pady=6)

        u = tk.Frame(c, bg=CARD2, padx=12, pady=10)
        u.pack(fill="x", pady=(0, 10))
        tk.Label(u, text="Upload Recorded Video Once to Cloud VPS (Loops 24/7)", bg=CARD2, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.var_opt = tk.BooleanVar(value=True)
        self.var_autostart = tk.BooleanVar(value=True)
        r = tk.Frame(u, bg=CARD2)
        r.pack(fill="x", pady=6)
        ttk.Checkbutton(r, text="Auto-Optimize on VPS (0% CPU Loop)", variable=self.var_opt).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(r, text="Auto-Start 24/7 Live after upload", variable=self.var_autostart).pack(side="left")
        tk.Button(r, text="Upload Recorded Video to VPS", bg=GREEN, fg="#fff", font=("Segoe UI", 9, "bold"), relief="flat", padx=12, pady=6, command=self._upload_to_vps).pack(side="right")

        self.prog = ttk.Progressbar(u, mode="determinate")
        self.prog.pack(fill="x", pady=(2, 4))
        self.lbl_up = tk.Label(u, text="Ready.", bg=CARD2, fg=MUTED, font=("Segoe UI", 9))
        self.lbl_up.pack(anchor="w")

        g = tk.Frame(c, bg=CARD2, padx=12, pady=10)
        g.pack(fill="x", pady=(0, 10))
        tk.Label(g, text="Or Download Directly on VPS from Google Cloud Storage / HTTP URL", bg=CARD2, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        gr = tk.Frame(g, bg=CARD2)
        gr.pack(fill="x", pady=(6, 0))
        self.var_gcs_url = tk.StringVar()
        ttk.Entry(gr, textvariable=self.var_gcs_url).pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Button(gr, text="Pull to VPS", bg=BLUE, fg="#fff", relief="flat", padx=12, pady=5, command=self._pull_url).pack(side="left")

        v = tk.Frame(c, bg=CARD2, padx=12, pady=10)
        v.pack(fill="both", expand=True)
        tk.Label(v, text="Videos Stored on Cloud VPS", bg=CARD2, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.tree_vids = ttk.Treeview(v, columns=("name", "size", "active"), show="headings", height=6)
        for col, w, t in [("name", 440, "Filename"), ("size", 110, "Size (MB)"), ("active", 120, "Status")]:
            self.tree_vids.heading(col, text=t)
            self.tree_vids.column(col, width=w)
        self.tree_vids.pack(fill="both", expand=True, pady=(0, 6))
        vb = tk.Frame(v, bg=CARD2)
        vb.pack(fill="x")
        tk.Button(vb, text="Loop Selected 24/7", bg=GREEN, fg="#fff", relief="flat", padx=10, pady=5, command=self._select_vps_vid).pack(side="left", padx=(0, 6))
        tk.Button(vb, text="Delete", bg=RED, fg="#fff", relief="flat", padx=10, pady=5, command=self._delete_vps_vid).pack(side="left", padx=6)
        tk.Button(vb, text="Refresh List", bg="#334155", fg="#fff", relief="flat", padx=10, pady=5, command=self._refresh_videos).pack(side="right")

    def _build_plat_tab(self):
        c = tk.Frame(self.t_plat, bg=CARD, padx=14, pady=12)
        c.pack(fill="both", expand=True, padx=4, pady=6)

        p = tk.Frame(c, bg=CARD2, padx=12, pady=10)
        p.pack(fill="both", expand=True, pady=(0, 10))
        tk.Label(p, text="Social Media Targets on Cloud VPS", bg=CARD2, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.tree_t = ttk.Treeview(p, columns=("en", "name", "plat", "url"), show="headings", height=6)
        for col, w, t in [("en", 65, "Active"), ("name", 150, "Label"), ("plat", 130, "Platform"), ("url", 460, "RTMP Target (Masked)")]:
            self.tree_t.heading(col, text=t)
            self.tree_t.column(col, width=w)
        self.tree_t.pack(fill="both", expand=True, pady=(0, 8))

        addf = tk.Frame(p, bg=CARD2)
        addf.pack(fill="x")
        self.v_tplat = tk.StringVar(value="Facebook Live")
        self.v_tname = tk.StringVar(value="Facebook Live")
        self.v_turl = tk.StringVar(value=PRESETS["Facebook Live"])
        self.v_tkey = tk.StringVar()

        cb = ttk.Combobox(addf, textvariable=self.v_tplat, values=list(PRESETS.keys()), state="readonly", width=15)
        cb.pack(side="left", padx=(0, 5))
        cb.bind("<<ComboboxSelected>>", lambda _e: (self.v_tname.set(self.v_tplat.get()), self.v_turl.set(PRESETS.get(self.v_tplat.get(), ""))))
        ttk.Entry(addf, textvariable=self.v_tname, width=14).pack(side="left", padx=4)
        ttk.Entry(addf, textvariable=self.v_turl, width=28).pack(side="left", padx=4)
        ttk.Entry(addf, textvariable=self.v_tkey, width=22, show="*").pack(side="left", padx=4)
        tk.Button(addf, text="+ Add", bg=GREEN, fg="#fff", relief="flat", padx=10, pady=4, command=self._add_target).pack(side="left", padx=4)

        tb = tk.Frame(p, bg=CARD2)
        tb.pack(fill="x", pady=(6, 0))
        tk.Button(tb, text="Toggle ON/OFF", bg="#475569", fg="#fff", relief="flat", padx=10, pady=4, command=self._toggle_target).pack(side="left", padx=(0, 6))
        tk.Button(tb, text="Delete Target", bg=RED, fg="#fff", relief="flat", padx=10, pady=4, command=self._del_target).pack(side="left")

        q = tk.Frame(c, bg=CARD2, padx=12, pady=10)
        q.pack(fill="x")
        tk.Label(q, text="Cloud Stream Quality", bg=CARD2, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        qr = tk.Frame(q, bg=CARD2)
        qr.pack(fill="x")
        self.v_qmode = tk.StringVar(value="copy")
        self.v_qori = tk.StringVar(value="16:9")
        self.v_qres = tk.StringVar(value="720p")
        self.v_qbit = tk.StringVar(value="2500k")
        for var, vals in [
            (self.v_qmode, ["copy", "encode"]),
            (self.v_qori, ["16:9", "9:16"]),
            (self.v_qres, ["480p", "720p", "1080p", "1440p"]),
            (self.v_qbit, ["1500k", "2500k", "3500k", "4500k", "6800k", "10000k", "13500k"]),
        ]:
            ttk.Combobox(qr, textvariable=var, values=vals, state="readonly", width=13).pack(side="left", padx=5)
        tk.Button(qr, text="Save Quality to VPS", bg=BLUE, fg="#fff", relief="flat", padx=12, pady=4, command=self._save_quality).pack(side="right")

    def _build_logs_tab(self):
        c = tk.Frame(self.t_logs, bg=CARD, padx=14, pady=12)
        c.pack(fill="both", expand=True, padx=4, pady=6)
        tk.Label(
            c,
            text="PC Shutdown Safe: Once LIVE above, close this app or shut down your PC — Oracle Cloud VPS keeps streaming 24/7!",
            bg="#14532d", fg="#4ade80", font=("Segoe UI", 9, "bold"), padx=10, pady=6
        ).pack(fill="x", pady=(0, 8))
        self.txt_logs = tk.Text(c, bg="#090c10", fg="#cbd5e1", font=("Consolas", 9), relief="flat", state="disabled")
        self.txt_logs.pack(fill="both", expand=True)

    def _fill_client_fields(self):
        self.var_url.set(self.saved.get("vps_url", DEFAULT_VPS_URL))
        self.var_tok.set(self.saved.get("token", DEFAULT_VPS_TOKEN))
        self.var_ssh_ip.set(self.saved.get("ssh_ip", DEFAULT_SSH_HOST))
        self.var_ssh_port.set(self.saved.get("ssh_port", DEFAULT_SSH_PORT))
        self.var_ssh_user.set(self.saved.get("ssh_user", DEFAULT_SSH_USER))
        self.var_ssh_key.set(self.saved.get("ssh_key", ""))
        self.client = CloudClient(self.var_url.get(), self.var_tok.get())

    def _pick_ssh_key(self):
        f = filedialog.askopenfilename(title="Select SSH Private Key", filetypes=[("Keys", "*.key *.pem *.*")])
        if f:
            self.var_ssh_key.set(f)

    def _deploy_via_ssh(self):
        ip = self.var_ssh_ip.get().strip()
        ssh_port = self.var_ssh_port.get().strip() or "22"
        user = self.var_ssh_user.get().strip() or "ubuntu"
        key = self.var_ssh_key.get().strip()
        if not ip:
            messagebox.showwarning("Missing Host", "Enter your VPS Host / IP.")
            return
        self._save_client_cfg()
        self.txt_deploy.delete("1.0", "end")
        self.txt_deploy.insert("end", f"Deploying to {user}@{ip}:{ssh_port}...\n")

        def worker():
            try:
                base_ssh = ["-o", "StrictHostKeyChecking=accept-new"]
                if key:
                    base_ssh += ["-i", key]
                ssh_args = [*base_ssh, "-p", ssh_port]
                scp_args = [*base_ssh, "-P", ssh_port]
                files = [
                    str(BASE_DIR / "vps_server.py"),
                    str(BASE_DIR / "cloud_mobile_app.html"),
                    str(BASE_DIR / "install_oracle_vps.sh"),
                ]
                subprocess.run(["ssh", *ssh_args, f"{user}@{ip}", "mkdir -p ~/live24_setup"], check=True, capture_output=True, text=True)
                subprocess.run(["scp", *scp_args, *files, f"{user}@{ip}:~/live24_setup/"], check=True, capture_output=True, text=True)
                res = subprocess.run(
                    ["ssh", *ssh_args, f"{user}@{ip}", "cd ~/live24_setup && sed -i 's/\\r$//' install_oracle_vps.sh && chmod +x install_oracle_vps.sh && sudo ./install_oracle_vps.sh"],
                    capture_output=True, text=True,
                )
                out = (res.stdout or "") + "\n" + (res.stderr or "")
                m_tok = re.search(r"Access Token:\s*(\S+)", out)
                self.root.after(0, lambda: self._on_deploy_done(res.returncode == 0, ip, m_tok.group(1) if m_tok else "", out))
            except Exception as exc:
                self.root.after(0, lambda: self._on_deploy_done(False, ip, "", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_deploy_done(self, ok: bool, ip: str, token: str, log_out: str):
        self.txt_deploy.insert("end", log_out + "\n")
        self.txt_deploy.see("end")
        if ok:
            if "instabox" not in ip.lower():
                self.var_url.set(f"http://{ip}:8900")
            if token:
                self.var_tok.set(token)
            self._save_client_cfg()
            self._connect_vps()
            messagebox.showinfo("Deployed!", "Cloud Server installed successfully!")
        else:
            messagebox.showerror("Deploy Failed", "See SSH output box for details.")

    def _connect_vps_silent(self):
        self._save_client_cfg()
        def w():
            try:
                snap = self.client.request("/api/status", timeout=4.0)
                ch_data = self.client.request("/api/channels", timeout=4.0)
                if not self._closing:
                    self.root.after(0, lambda: (self._apply_snap(snap), self._apply_channels_data(ch_data), self._refresh_videos()))
            except Exception:
                pass
        threading.Thread(target=w, daemon=True).start()

    def _connect_vps(self):
        self._save_client_cfg()
        try:
            snap = self.client.request("/api/status")
            ch_data = self.client.request("/api/channels")
            self.connected = True
            self._apply_snap(snap)
            self._apply_channels_data(ch_data)
            self._refresh_videos()
        except Exception as exc:
            self.connected = False
            self.lbl_conn.config(text="OFFLINE", bg=RED)
            messagebox.showerror("Connection Failed", str(exc))

    def _cloud_act(self, action: str):
        self._save_client_cfg()
        try:
            self.client.request(f"/api/{action}", method="POST")
            snap = self.client.request("/api/status")
            self._apply_snap(snap)
        except Exception as exc:
            messagebox.showerror("Cloud Action Error", str(exc))

    def _upload_to_vps(self):
        f = filedialog.askopenfilename(title="Select Recorded Video to Upload to Cloud VPS", filetypes=[("Videos", "*.mp4 *.mkv *.mov *.m4v *.ts *.webm"), ("All", "*.*")])
        if not f:
            return
        self._save_client_cfg()
        opt = self.var_opt.get()
        auto = self.var_autostart.get()
        self.prog["value"] = 0
        self.lbl_up.config(text=f"Uploading {Path(f).name} to Cloud VPS...")

        def worker():
            try:
                res = self.client.upload_file_chunked(
                    f, opt, auto,
                    lambda s, tot: self.root.after(0, lambda: self._set_prog(s, tot)),
                )
                self.root.after(0, lambda: (self.lbl_up.config(text=res.get("message", "Uploaded!")), self._refresh_videos()))
            except Exception as exc:
                self.root.after(0, lambda: (self.lbl_up.config(text=f"Error: {exc}"), messagebox.showerror("Upload Failed", str(exc))))

        threading.Thread(target=worker, daemon=True).start()

    def _set_prog(self, sent: int, total: int):
        pct = (sent / total * 100) if total else 0
        self.prog["value"] = pct
        self.lbl_up.config(text=f"Uploading to Cloud VPS: {pct:.1f}% ({sent/1048576:.1f} / {total/1048576:.1f} MB)")

    def _pull_url(self):
        u = self.var_gcs_url.get().strip()
        if not u:
            return
        try:
            r = self.client.request("/api/pull_url", "POST", {"url": u, "optimize": self.var_opt.get(), "autostart": self.var_autostart.get()})
            messagebox.showinfo("Downloading on VPS", r.get("message", "Started!"))
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _refresh_videos(self):
        if not self.client.configured():
            return
        try:
            d = self.client.request("/api/videos")
            for item in self.tree_vids.get_children():
                self.tree_vids.delete(item)
            ap = d.get("active_path", "")
            for v in d.get("videos", []):
                self.tree_vids.insert("", "end", iid=v["name"], values=(v["name"], v["size_mb"], "ACTIVE LOOP" if v["path"] == ap else "Stored"))
        except Exception:
            pass

    def _select_vps_vid(self):
        sel = self.tree_vids.selection()
        if not sel:
            return
        try:
            self.client.request("/api/select", "POST", {"name": sel[0], "autostart": True})
            self._refresh_videos()
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _delete_vps_vid(self):
        sel = self.tree_vids.selection()
        if not sel:
            return
        try:
            self.client.request("/api/delete", "POST", {"name": sel[0]})
            self._refresh_videos()
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _add_target(self):
        try:
            self.client.request("/api/targets/add", "POST", {
                "platform": self.v_tplat.get(),
                "name": self.v_tname.get(),
                "rtmp_url": self.v_turl.get(),
                "stream_key": self.v_tkey.get(),
            })
            self.v_tkey.set("")
            self._apply_snap(self.client.request("/api/status"))
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _toggle_target(self):
        sel = self.tree_t.selection()
        if not sel:
            return
        try:
            self.client.request("/api/targets/toggle", "POST", {"idx": int(sel[0])})
            self._apply_snap(self.client.request("/api/status"))
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _del_target(self):
        sel = self.tree_t.selection()
        if not sel:
            return
        try:
            self.client.request("/api/targets/delete", "POST", {"idx": int(sel[0])})
            self._apply_snap(self.client.request("/api/status"))
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _save_quality(self):
        try:
            self.client.request("/api/settings", "POST", {
                "encoding_mode": self.v_qmode.get(),
                "orientation": self.v_qori.get(),
                "resolution": self.v_qres.get(),
                "video_bitrate": self.v_qbit.get(),
            })
            messagebox.showinfo("Saved", "Cloud VPS quality settings updated.")
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _refresh_channels(self):
        if not self.client.configured():
            return
        d = self.client.request("/api/channels", timeout=3.0)
        self._apply_channels_data(d)

    def _apply_channels_data(self, d: dict):
        chs = d.get("channels") or []
        vids = d.get("videos") or []
        self._mc_cache = chs
        self._vps_videos_cache = vids
        self.lbl_mc_count.config(text=f"Active: {d.get('live_count', 0)} / {len(chs)}")
        prev_sel = self.tree_ch.selection()
        for item in self.tree_ch.get_children():
            self.tree_ch.delete(item)
        for ch in chs:
            st = ch.get("stats") or {}
            pl = ch.get("playlist_videos") or []
            vid_lbl = ch.get("video_name") or "(none)"
            if len(pl) >= 2:
                vid_lbl = f"{pl[0]} [+{len(pl)-1} playlist]"
            fr_h = int(ch.get("fresh_restart_hours") or 0)
            mode_lbl = f"{ch.get('encoding_mode','copy')} {ch.get('video_bitrate','2500k')}" + (f" ({fr_h}h)" if fr_h > 0 else "")
            self.tree_ch.insert(
                "", "end", iid=ch["id"],
                values=(
                    ch.get("name", ""),
                    ch.get("platform", ""),
                    vid_lbl,
                    ch.get("masked_url") or "(no key)",
                    mode_lbl,
                    ch.get("status", "IDLE"),
                    fmt_uptime(int(ch.get("uptime_sec") or 0)),
                    st.get("bitrate", "-"),
                    st.get("fps", "-"),
                ),
            )
        if prev_sel and prev_sel[0] in self.tree_ch.get_children():
            self.tree_ch.selection_set(prev_sel[0])

    def _channel_dialog(self, existing: Optional[dict]):
        try:
            vdata = self.client.request("/api/videos", timeout=3.0)
            self._vps_videos_cache = vdata.get("videos") or []
        except Exception:
            pass

        dlg = tk.Toplevel(self.root)
        dlg.title("Edit Channel" if existing else "Add Multi-Stream Channel")
        dlg.geometry("580x530")
        dlg.configure(bg=CARD)
        dlg.transient(self.root)
        dlg.grab_set()

        v_name = tk.StringVar(value=existing["name"] if existing else f"Channel {len(self._mc_cache) + 1}")
        v_plat = tk.StringVar(value=existing["platform"] if existing else "YouTube Live")
        v_url = tk.StringVar(value=existing["rtmp_url"] if existing else PRESETS["YouTube Live"])
        v_key = tk.StringVar(value="")
        v_vid = tk.StringVar(value=existing.get("video_name", "") if existing else "")
        v_mode = tk.StringVar(value=existing.get("encoding_mode", "copy") if existing else "copy")
        v_ori = tk.StringVar(value=existing.get("orientation", "16:9") if existing else "16:9")
        v_res = tk.StringVar(value=existing.get("resolution", "1080p") if existing else "1080p")
        v_bit = tk.StringVar(value=existing.get("video_bitrate", "13500k") if existing else "13500k")
        v_playlist = tk.StringVar(value=", ".join(existing.get("playlist_videos") or []) if existing else "")
        v_restart = tk.StringVar(value=str(int(existing.get("fresh_restart_hours", 0) or 0)) if existing else "0")

        frm = tk.Frame(dlg, bg=CARD, padx=16, pady=12)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)

        vid_names = [v["name"] for v in self._vps_videos_cache]

        def on_plat(_e=None):
            p = PRESETS.get(v_plat.get(), "")
            if p:
                v_url.set(p)

        def pick_playlist():
            if not vid_names:
                messagebox.showinfo("No Videos", "No videos found on VPS yet.", parent=dlg)
                return
            pdlg = tk.Toplevel(dlg)
            pdlg.title("Pick 2+ Playlist Videos (Same Resolution/Bitrate)")
            pdlg.geometry("420x340")
            pdlg.configure(bg=CARD)
            pdlg.transient(dlg)
            pdlg.grab_set()
            tk.Label(pdlg, text="Select 2+ videos to loop sequentially:", bg=CARD, fg=FG, font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
            lb = tk.Listbox(pdlg, selectmode="multiple", bg="#0f172a", fg=FG, selectbackground=BLUE, relief="flat")
            lb.pack(fill="both", expand=True, padx=12, pady=4)
            cur = {x.strip() for x in v_playlist.get().split(",") if x.strip()}
            for i, vn in enumerate(vid_names):
                lb.insert("end", vn)
                if vn in cur:
                    lb.selection_set(i)

            def apply_pl():
                picked = [vid_names[i] for i in lb.curselection()]
                v_playlist.set(", ".join(picked))
                if picked and not v_vid.get().strip():
                    v_vid.set(picked[0])
                pdlg.destroy()

            tk.Button(pdlg, text="Apply Playlist", bg=GREEN, fg="#fff", relief="flat", padx=12, pady=6, command=apply_pl).pack(pady=8)

        def make_playlist_row(parent):
            f = tk.Frame(parent, bg=CARD)
            f.columnconfigure(0, weight=1)
            ttk.Entry(f, textvariable=v_playlist).grid(row=0, column=0, sticky="ew")
            tk.Button(f, text="Pick...", bg="#334155", fg="#fff", relief="flat", padx=8, pady=2, command=pick_playlist).grid(row=0, column=1, padx=(6, 0))
            return f

        rows = [
            ("Channel Name", lambda p: ttk.Entry(p, textvariable=v_name)),
            ("Platform", lambda p: ttk.Combobox(p, textvariable=v_plat, values=list(PRESETS.keys()), state="readonly")),
            ("RTMP URL", lambda p: ttk.Entry(p, textvariable=v_url)),
            ("Stream Key", lambda p: ttk.Entry(p, textvariable=v_key, show="*")),
            ("VPS Video", lambda p: ttk.Combobox(p, textvariable=v_vid, values=vid_names)),
            ("Encoding", lambda p: ttk.Combobox(p, textvariable=v_mode, values=["copy", "encode"], state="readonly")),
            ("Orientation", lambda p: ttk.Combobox(p, textvariable=v_ori, values=["16:9", "9:16"], state="readonly")),
            ("Resolution", lambda p: ttk.Combobox(p, textvariable=v_res, values=["480p", "720p", "1080p", "1440p"], state="readonly")),
            ("Bitrate (CBR)", lambda p: ttk.Combobox(p, textvariable=v_bit, values=["2500k", "3500k", "4500k", "6800k", "10000k", "13500k"])),
            ("Playlist (2+ Vids)", make_playlist_row),
            ("Fresh Restart (h)", lambda p: ttk.Combobox(p, textvariable=v_restart, values=["0", "6", "8", "12"], state="readonly")),
        ]
        for r, (lbl, fn) in enumerate(rows):
            tk.Label(frm, text=lbl, bg=CARD, fg=MUTED, width=15, anchor="w").grid(row=r, column=0, pady=4)
            w = fn(frm)
            w.grid(row=r, column=1, sticky="ew", pady=4)
            if lbl == "Platform":
                w.bind("<<ComboboxSelected>>", on_plat)

        if existing:
            tk.Label(frm, text="(Leave Stream Key blank to keep existing key)", bg=CARD, fg=AMBER, font=("Segoe UI", 8)).grid(row=11, column=1, sticky="w")

        def save():
            pl_list = [x.strip() for x in v_playlist.get().split(",") if x.strip()]
            vid_val = v_vid.get().strip() or (pl_list[0] if pl_list else "")
            try:
                restart_h = int(v_restart.get().strip() or "0")
            except ValueError:
                restart_h = 0
            payload = {
                "name": v_name.get().strip(),
                "platform": v_plat.get(),
                "rtmp_url": v_url.get().strip(),
                "video_name": vid_val,
                "encoding_mode": v_mode.get(),
                "orientation": v_ori.get(),
                "resolution": v_res.get(),
                "video_bitrate": v_bit.get().strip() or "13500k",
                "playlist_videos": pl_list,
                "fresh_restart_hours": restart_h,
            }
            if v_key.get().strip():
                payload["stream_key"] = v_key.get().strip()
            try:
                if existing:
                    payload["id"] = existing["id"]
                    self.client.request("/api/channels/update", "POST", payload)
                else:
                    self.client.request("/api/channels/add", "POST", payload)
                self._refresh_channels()
                dlg.destroy()
            except Exception as exc:
                messagebox.showerror("Save Failed", str(exc))

        bf = tk.Frame(frm, bg=CARD)
        bf.grid(row=12, column=0, columnspan=2, sticky="e", pady=(10, 0))
        tk.Button(bf, text="Cancel", bg="#334155", fg="#fff", relief="flat", padx=12, pady=5, command=dlg.destroy).pack(side="left", padx=6)
        tk.Button(bf, text="Save Channel", bg=GREEN, fg="#fff", relief="flat", padx=12, pady=5, command=save).pack(side="left")

    def _selected_channel(self) -> Optional[dict]:
        sel = self.tree_ch.selection()
        if not sel:
            messagebox.showinfo("Select Channel", "Select a channel row first.")
            return None
        cid = sel[0]
        for ch in self._mc_cache:
            if ch["id"] == cid:
                return ch
        return None

    def _edit_selected_channel(self):
        ch = self._selected_channel()
        if ch:
            self._channel_dialog(ch)

    def _upload_to_selected_channel(self):
        ch = self._selected_channel()
        if not ch:
            return
        f = filedialog.askopenfilename(title=f"Upload Video for {ch['name']}", filetypes=[("Videos", "*.mp4 *.mkv *.mov *.m4v *.ts *.webm"), ("All", "*.*")])
        if not f:
            return
        self.mc_prog["value"] = 0
        self.lbl_mc_up.config(text=f"Uploading {Path(f).name} -> {ch['name']}...")

        def worker():
            try:
                res = self.client.upload_file_chunked(
                    f, True, False,
                    lambda s, tot: self.root.after(0, lambda: (
                        self.mc_prog.configure(value=(s / tot * 100) if tot else 0),
                        self.lbl_mc_up.configure(text=f"Uploading to {ch['name']}: {(s/tot*100):.1f}%"),
                    )),
                    channel_id=ch["id"],
                )
                self.root.after(0, lambda: (self.lbl_mc_up.configure(text=res.get("message", "Done!")), self._refresh_channels(), self._refresh_videos()))
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("Upload Failed", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _mc_selected(self, action: str):
        ch = self._selected_channel()
        if not ch:
            return
        try:
            self.client.request(f"/api/channels/{action}", "POST", {"id": ch["id"]})
            self._refresh_channels()
        except Exception as exc:
            messagebox.showerror("Channel Action Failed", str(exc))

    def _mc_all(self, action: str):
        try:
            res = self.client.request(f"/api/channels/{action}", "POST", timeout=10.0)
            self._refresh_channels()
            if res.get("errors"):
                messagebox.showwarning("Some Channels Skipped", "\n".join(res["errors"]))
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _reoptimize_selected_channel(self):
        ch = self._selected_channel()
        if not ch:
            return
        vname = ch.get("video_name", "")
        if not vname:
            messagebox.showwarning("No Video", "Assign a video to this channel first.")
            return
        bit = ch.get("video_bitrate") or "13500k"
        res = ch.get("resolution") or "1080p"
        ori = ch.get("orientation") or "9:16"
        if not messagebox.askyesno(
            "Re-Optimize Video to CBR",
            f"Re-encode '{vname}' on VPS to {ori} {res} @ {bit} strict CBR and switch '{ch['name']}' to 0% CPU copy mode?\n\n(Stream will auto-restart once optimization finishes.)",
        ):
            return
        try:
            r = self.client.request("/api/optimize_video", "POST", {
                "name": vname,
                "orientation": ori,
                "resolution": res,
                "fps": int(ch.get("fps") or 30),
                "video_bitrate": bit,
                "channel_id": ch["id"],
            })
            self.lbl_mc_up.config(text=r.get("message", "Re-optimizing on VPS..."))
            messagebox.showinfo("Optimizing on VPS", r.get("message", "Started!"))
        except Exception as exc:
            messagebox.showerror("Optimize Error", str(exc))

    def _delete_selected_channel(self):
        ch = self._selected_channel()
        if not ch:
            return
        if not messagebox.askyesno("Delete Channel", f"Stop and delete '{ch['name']}'?"):
            return
        try:
            self.client.request("/api/channels/delete", "POST", {"id": ch["id"]})
            self._refresh_channels()
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _view_channel_logs(self):
        ch = self._selected_channel()
        if not ch:
            return
        try:
            d = self.client.request(f"/api/channels/logs?id={urllib.parse.quote(ch['id'])}")
            messagebox.showinfo(f"Logs - {ch['name']}", "\n".join(d.get("logs") or ["No logs yet."])[-3000:])
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _apply_snap(self, s: dict):
        self.connected = True
        self.lbl_conn.config(text="CONNECTED (VPS)", bg="#14532d", fg="#4ade80")
        st = s.get("status", "IDLE")
        ch_live = int(s.get("channels_live") or 0)
        if ch_live > 0:
            self.lbl_status.config(text=f"{ch_live} CH LIVE", bg=GREEN)
        else:
            self.lbl_status.config(text=st, bg={"LIVE": GREEN, "STARTING": AMBER, "RECONNECTING": AMBER, "ERROR": RED}.get(st, "#263042"))
        running = bool(s.get("running"))
        self.btn_start.config(state="disabled" if running else "normal")
        self.btn_stop.config(state="normal" if running else "disabled")
        stats = s.get("stats") or {}
        self.lbl_stats.config(
            text=f"Multi-Channels Live: {ch_live}/{s.get('channels_total', 0)}  |  Main Uptime: {fmt_uptime(int(s.get('uptime_sec') or 0))}  |  "
                 f"Bitrate: {stats.get('bitrate','-')}  |  VPS Free Disk: {s.get('disk_free_gb','-')} GB"
        )
        cfg = s.get("config") or {}
        for item in self.tree_t.get_children():
            self.tree_t.delete(item)
        for i, t in enumerate(cfg.get("targets") or []):
            self.tree_t.insert("", "end", iid=str(i), values=("YES" if t["enabled"] else "NO", t["name"], t["platform"], t["masked"]))

        self.txt_logs.config(state="normal")
        self.txt_logs.delete("1.0", "end")
        self.txt_logs.insert("end", "\n".join(s.get("logs") or []))
        self.txt_logs.see("end")
        self.txt_logs.config(state="disabled")

    def _poll_loop(self):
        if self._closing:
            return
        if self.connected and self.client.configured():
            def w():
                try:
                    snap = self.client.request("/api/status", timeout=2.5)
                    ch_data = self.client.request("/api/channels", timeout=2.5)
                    if not self._closing:
                        self.root.after(0, lambda: (self._apply_snap(snap), self._apply_channels_data(ch_data)))
                except Exception:
                    if not self._closing:
                        self.root.after(0, lambda: self.lbl_conn.config(text="RECONNECTING...", bg=AMBER, fg="#fff"))
            threading.Thread(target=w, daemon=True).start()
        try:
            self.root.after(2000, self._poll_loop)
        except Exception:
            pass

    def _on_close(self):
        self._closing = True
        self.root.destroy()


def main():
    root = tk.Tk()
    CloudPCApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
