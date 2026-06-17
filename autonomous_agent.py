#!/usr/bin/env python3
"""
Autonomous Agent — runs for 9 minutes per invocation.
Called by cron every 10 minutes → near-continuous 24/7 operation.
Processes: Discord messages (via IM), task queue, AI workflows.
"""
import json, subprocess, sys, os, time, urllib.request, threading, signal

BASE = "/home/z/my-project"
QUEUE_FILE = f"{BASE}/autonomous_queue.json"
LOG_FILE = f"{BASE}/autonomous.log"
AI_SCRIPT = f"{BASE}/tg_ai.ts"  # Reuse the AI script
RUNTIME = 540  # 9 minutes (leaves buffer for 10-min cron)

running = True

def log(msg):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
    except:
        pass

# ═══ TASK QUEUE ═══
def load_queue():
    try:
        with open(QUEUE_FILE) as f:
            return json.load(f)
    except:
        return {"tasks": [], "stats": {"total": 0, "done": 0, "failed": 0}}

def save_queue(data):
    with open(QUEUE_FILE, "w") as f:
        json.dump(data, f, indent=2)

def add_task(prompt, task_type="chat", priority=5, source="discord"):
    data = load_queue()
    task = {
        "id": str(int(time.time() * 1000))[-6:],
        "type": task_type,
        "prompt": prompt,
        "priority": priority,
        "status": "pending",
        "result": None,
        "error": None,
        "source": source,
        "created": time.time(),
        "retries": 0,
    }
    data["tasks"].append(task)
    data["stats"]["total"] += 1
    save_queue(data)
    log(f"TASK+ {task['id']} [{task_type}] {prompt[:50]}")
    return task

def next_task():
    data = load_queue()
    pending = [t for t in data["tasks"] if t["status"] == "pending"]
    if not pending:
        return None, data
    pending.sort(key=lambda t: (-t["priority"], t["created"]))
    task = pending[0]
    task["status"] = "running"
    save_queue(data)
    return task, data

def finish_task(task_id, result, data=None, success=True):
    if data is None:
        data = load_queue()
    for t in data["tasks"]:
        if t["id"] == task_id:
            if success:
                t["status"] = "done"
                t["result"] = result[:500]
                data["stats"]["done"] += 1
            else:
                t["retries"] += 1
                if t["retries"] >= 2:
                    t["status"] = "failed"
                    t["error"] = result[:200]
                    data["stats"]["failed"] += 1
                else:
                    t["status"] = "pending"
            break
    save_queue(data)
    return data

def queue_summary():
    data = load_queue()
    by_s = {}
    for t in data["tasks"]:
        by_s[t["status"]] = by_s.get(t["status"], 0) + 1
    recent = sorted(data["tasks"], key=lambda t: t["created"], reverse=True)[:5]
    lines = [f"Queue: {by_s.get('pending',0)} pending | {by_s.get('running',0)} running | {by_s.get('done',0)} done | {by_s.get('failed',0)} failed",
             f"Total: {data['stats']['total']}"]
    for t in recent:
        icons = {"pending":"⏳","running":"🔄","done":"✅","failed":"❌"}
        lines.append(f"  {icons.get(t['status'],'?')} [{t['id']}] {t['type']}: {t['prompt'][:50]}")
    return "\n".join(lines)

# ═══ AI ═══
def call_ai(prompt, task_type="chat"):
    prompts = {
        "chat": "You are Super Z, a helpful AI assistant. Respond in the user's language. Be concise.",
        "research": "You are a research assistant. Provide thorough, well-structured summaries.",
        "code": "You are an expert programmer. Provide clean code with explanations.",
        "analyze": "You are a data analyst. Provide analysis with insights.",
    }
    sys_p = prompts.get(task_type, prompts["chat"])
    script = f'''import ZAI from 'z-ai-web-dev-sdk';
async function main() {{
  const zai = await ZAI.create();
  const c = await zai.chat.completions.create({{
    messages: [
      {{ role: 'system', content: {json.dumps(sys_p)} }},
      {{ role: 'user', content: {json.dumps(prompt)} }}
    ],
    max_tokens: 4096, temperature: 0.7
  }});
  console.log(c.choices?.[0]?.message?.content || '');
}}
main().catch(e => {{ console.error("ERR:" + e.message); process.exit(1); }});
'''
    tmp = f"{BASE}/.auto_ai.ts"
    try:
        with open(tmp, "w") as f:
            f.write(script)
        r = subprocess.run(["bun", "run", tmp], capture_output=True, text=True, timeout=180, cwd=BASE)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
        return None
    except:
        return None
    finally:
        try: os.remove(tmp)
        except: pass

# ═══ TG BRIDGE (still works when TG comes back) ═══
TG_TOKEN = "8986214542:AAFWMx1WIQkxHgwMo8pOrxbFh98QWyyB3jY"
TG_USER = 1212428013
TG_API = f"https://api.telegram.org/bot{TG_TOKEN}"
TG_OFFSET = f"{BASE}/tg_offset.json"

def tg_send(text):
    try:
        data = json.dumps({"chat_id": TG_USER, "text": text}).encode()
        req = urllib.request.Request(f"{TG_API}/sendMessage", data=data, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
    except:
        pass

def tg_poll():
    """Poll TG for messages, queue them for processing."""
    try:
        with open(TG_OFFSET) as f:
            offset = json.load(f).get("offset", 0)
    except:
        offset = 0
    try:
        url = f"{TG_API}/getUpdates?offset={offset+1}&timeout=5&allowed_updates=[\"message\"]"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        for u in data.get("result", []):
            msg = u.get("message", {})
            if msg.get("from", {}).get("id") != TG_USER:
                continue
            text = msg.get("text", "")
            if not text:
                continue
            with open(TG_OFFSET, "w") as f:
                json.dump({"offset": u["update_id"]}, f)
            
            # Route commands
            if text.startswith("/task "):
                parts = text[6:].strip()
                ttype = "chat"
                for tt in ("research", "code", "analyze"):
                    if parts.lower().startswith(tt + " "):
                        ttype = tt
                        parts = parts[len(tt):].strip()
                        break
                priority = 15 if parts.startswith("!") else 5
                if parts.startswith("!"): parts = parts[1:].strip()
                task = add_task(parts, ttype, priority, "telegram")
                tg_send(f"📋 Task queued: {task['id']}\n{parts[:80]}")
            elif text in ("/queue", "/q"):
                tg_send(queue_summary())
            elif text in ("/help", "/start"):
                tg_send("Super Z autonomous bot active.\n/task <prompt> to queue work.\n/queue to check status.")
            else:
                # Instant AI response via TG
                log(f"TG_MSG: {text[:60]}")
                response = call_ai(text, "chat")
                if response:
                    tg_send(response)
                    log(f"TG_REPLIED: {response[:50]}")
    except Exception as e:
        log(f"TG_POLL_ERR: {e}")

# ═══ MAIN LOOP ═══
def process_tasks():
    """Process up to 3 tasks from queue."""
    processed = 0
    while processed < 3:
        task, data = next_task()
        if not task:
            break
        tid = task["id"]
        ttype = task["type"]
        prompt = task["prompt"]
        source = task.get("source", "unknown")
        log(f"PROCESS {tid} [{ttype}] {prompt[:50]}")

        if ttype == "img":
            try:
                fp = f"{BASE}/download/auto_{tid}.png"
                subprocess.run(["z-ai-generate", "-p", prompt, "-o", fp, "-s", "1024x1024"], timeout=120, capture_output=True)
                if os.path.exists(fp):
                    # Send to TG if source was telegram
                    if source == "telegram":
                        import mimetypes
                        mime = mimetypes.guess_type(fp)[0] or "application/octet-stream"
                        fn = os.path.basename(fp)
                        boundary = "----Auto" + str(int(time.time()))
                        with open(fp, "rb") as f: fd = f.read()
                        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{TG_USER}\r\n'
                                f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{fn}"\r\n'
                                f'Content-Type: {mime}\r\n\r\n').encode() + fd + f'\r\n--{boundary}--\r\n'.encode()
                        req = urllib.request.Request(f"{TG_API}/sendDocument", data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
                        urllib.request.urlopen(req, timeout=60)
                    data = finish_task(tid, f"Image: {fp}", data, True)
                else:
                    data = finish_task(tid, "Generation failed", data, False)
            except Exception as e:
                data = finish_task(tid, str(e), data, False)
        else:
            result = call_ai(prompt, ttype)
            if result:
                data = finish_task(tid, result, data, True)
                log(f"DONE {tid}")
            else:
                data = finish_task(tid, "No AI response", data, False)
                log(f"FAIL {tid}")
        processed += 1
    return processed

def main():
    global running
    start = time.time()
    log("=" * 50)
    log("AUTONOMOUS AGENT START")
    log(f"Runtime: {RUNTIME}s | Queue: {QUEUE_FILE}")
    log("=" * 50)

    def shutdown(sig, frame):
        global running
        log(f"Shutdown ({sig})")
        running = False
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    cycle = 0
    while running and (time.time() - start) < RUNTIME:
        cycle += 1
        elapsed = int(time.time() - start)
        remaining = RUNTIME - elapsed
        log(f"--- Cycle {cycle} ({elapsed}s elapsed, {remaining}s left) ---")

        # 1. Poll TG
        tg_poll()

        # 2. Process queue
        n = process_tasks()
        if n > 0:
            log(f"Processed {n} tasks this cycle")

        # 3. Clean old done/failed tasks (keep last 20)
        data = load_queue()
        active = [t for t in data["tasks"] if t["status"] in ("pending", "running")]
        done = sorted([t for t in data["tasks"] if t["status"] in ("done", "failed")], key=lambda t: t["created"], reverse=True)[:20]
        data["tasks"] = active + done
        save_queue(data)

        # 4. Sleep until next cycle (poll every 30s within the 9-min window)
        if running and (time.time() - start) < RUNTIME:
            time.sleep(30)

    log(f"AUTONOMOUS AGENT END (ran {int(time.time()-start)}s, {cycle} cycles)")

if __name__ == "__main__":
    main()