#!/usr/bin/env python3
"""
Discord Autonomous Agent Cycle
================================
Called by cron every 5 minutes (single-shot).
Processes task queue, runs AI agents, saves results.
This is the ONLY way to do "autonomous" work in z.ai sandbox
since background processes die between bash invocations.

Usage (manual):  python3 discord_agent_cycle.py
Usage (cron):    Already scheduled via cron tool
"""
import json, subprocess, sys, os, time, glob, shutil

BASE = "/home/z/my-project"
QUEUE_FILE = f"{BASE}/autonomous_queue.json"
LOG_FILE = f"{BASE}/agent_cycle.log"
RESULTS_DIR = f"{BASE}/agent_results"
MAX_TASKS_PER_CYCLE = 5
AI_TIMEOUT = 120  # seconds per AI call

# Ensure dirs
os.makedirs(RESULTS_DIR, exist_ok=True)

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
        json.dump(data, f, indent=2, ensure_ascii=False)

def get_pending_tasks():
    data = load_queue()
    pending = [t for t in data["tasks"] if t["status"] == "pending"]
    pending.sort(key=lambda t: (-t["priority"], t["created"]))
    return pending[:MAX_TASKS_PER_CYCLE], data

def mark_running(task_id, data):
    for t in data["tasks"]:
        if t["id"] == task_id:
            t["status"] = "running"
            t["started_at"] = time.time()
            break
    save_queue(data)
    return data

def mark_done(task_id, result, data, success=True):
    for t in data["tasks"]:
        if t["id"] == task_id:
            if success:
                t["status"] = "done"
                t["result"] = result[:1000]
                t["completed_at"] = time.time()
                data["stats"]["done"] += 1
                # Save full result to file
                result_file = f"{RESULTS_DIR}/{t['id']}_result.txt"
                with open(result_file, "w") as f:
                    f.write(result)
            else:
                t["retries"] = t.get("retries", 0) + 1
                if t["retries"] >= 2:
                    t["status"] = "failed"
                    t["error"] = str(result)[:300]
                    data["stats"]["failed"] += 1
                else:
                    t["status"] = "pending"  # retry later
                    t["last_error"] = str(result)[:200]
            break
    save_queue(data)
    return data

def cleanup_old_tasks(data):
    """Keep only last 50 completed/failed tasks."""
    active = [t for t in data["tasks"] if t["status"] in ("pending", "running")]
    finished = sorted(
        [t for t in data["tasks"] if t["status"] in ("done", "failed")],
        key=lambda t: t.get("completed_at", t.get("created", 0)),
        reverse=True
    )[:50]
    data["tasks"] = active + finished
    save_queue(data)

def queue_summary():
    data = load_queue()
    by_s = {}
    for t in data["tasks"]:
        s = t["status"]
        by_s[s] = by_s.get(s, 0) + 1
    recent = sorted(data["tasks"], key=lambda t: t.get("created", 0), reverse=True)[:8]
    lines = [
        "=== Agent Queue Status ===",
        f"Pending: {by_s.get('pending',0)} | Running: {by_s.get('running',0)} | Done: {by_s.get('done',0)} | Failed: {by_s.get('failed',0)}",
        f"Total processed: {data['stats']['done']}/{data['stats']['total']}",
        "",
        "Recent tasks:"
    ]
    for t in recent:
        icons = {"pending": "⏳", "running": "🔄", "done": "✅", "failed": "❌"}
        icon = icons.get(t["status"], "?")
        lines.append(f"  {icon} [{t['id']}] {t['type']}: {t['prompt'][:60]}")
    return "\n".join(lines)

# ═══ AI ENGINE ═══
def call_ai(prompt, task_type="chat"):
    """Call AI via z-ai-web-dev-sdk (bun)."""
    system_prompts = {
        "chat": "You are Super Z, a helpful AI assistant. Respond in the user's language. Be thorough but concise.",
        "research": "You are a research assistant. Provide detailed, well-structured analysis. Include key findings, data points, and actionable insights.",
        "code": "You are an expert programmer. Provide clean, well-commented code with clear explanations. Include usage examples.",
        "analyze": "You are a data analyst. Provide detailed analysis with insights, patterns, and recommendations.",
        "creative": "You are a creative writer. Generate engaging, original content with vivid descriptions.",
    }
    sys_prompt = system_prompts.get(task_type, system_prompts["chat"])
    
    script = f'''import ZAI from 'z-ai-web-dev-sdk';
async function main() {{
  const zai = await ZAI.create();
  const c = await zai.chat.completions.create({{
    messages: [
      {{ role: 'system', content: {json.dumps(sys_prompt)} }},
      {{ role: 'user', content: {json.dumps(prompt)} }}
    ],
    max_tokens: 4096,
    temperature: 0.7
  }});
  console.log(c.choices?.[0]?.message?.content || 'No response');
}}
main().catch(e => {{ console.error("AI_ERROR:" + e.message); process.exit(1); }});
'''
    tmp_script = f"{BASE}/.cycle_ai_{int(time.time())}.ts"
    try:
        with open(tmp_script, "w") as f:
            f.write(script)
        result = subprocess.run(
            ["bun", "run", tmp_script],
            capture_output=True, text=True, timeout=AI_TIMEOUT,
            cwd=BASE
        )
        if result.returncode == 0 and result.stdout.strip():
            output = result.stdout.strip()
            if not output.startswith("No response"):
                return output
        return None
    except subprocess.TimeoutExpired:
        log(f"AI call timed out after {AI_TIMEOUT}s")
        return None
    except Exception as e:
        log(f"AI call error: {e}")
        return None
    finally:
        try:
            os.remove(tmp_script)
        except:
            pass

def generate_image(prompt):
    """Generate image via z-ai CLI."""
    output_path = f"{RESULTS_DIR}/img_{int(time.time())}.png"
    try:
        result = subprocess.run(
            ["z-ai-generate", "-p", prompt, "-o", output_path, "-s", "1024x1024"],
            capture_output=True, text=True, timeout=120, cwd=BASE
        )
        if os.path.exists(output_path):
            return output_path
        return None
    except:
        return None

# ═══ MAIN PROCESSOR ═══
def process_queue():
    """Process pending tasks from the queue."""
    pending, data = get_pending_tasks()
    if not pending:
        log("No pending tasks in queue.")
        return 0
    
    processed = 0
    for task in pending:
        tid = task["id"]
        ttype = task["type"]
        prompt = task["prompt"]
        log(f"Processing task {tid} [{ttype}]: {prompt[:80]}")
        
        data = mark_running(tid, data)
        
        try:
            if ttype == "image" or ttype == "img":
                img_path = generate_image(prompt)
                if img_path:
                    data = mark_done(tid, f"Image saved: {img_path}", data, True)
                    log(f"Task {tid} DONE - image: {img_path}")
                else:
                    data = mark_done(tid, "Image generation failed", data, False)
                    log(f"Task {tid} FAILED - image gen failed")
            else:
                result = call_ai(prompt, ttype)
                if result:
                    data = mark_done(tid, result, data, True)
                    log(f"Task {tid} DONE - {len(result)} chars")
                else:
                    data = mark_done(tid, "AI returned no response", data, False)
                    log(f"Task {tid} FAILED - no AI response")
        except Exception as e:
            data = mark_done(tid, str(e), data, False)
            log(f"Task {tid} ERROR: {e}")
        
        processed += 1
    
    return processed

def main():
    start_time = time.time()
    log("=" * 60)
    log("DISCORD AUTONOMOUS AGENT CYCLE START")
    log(f"Queue: {QUEUE_FILE} | Results: {RESULTS_DIR}")
    log("=" * 60)
    
    # 1. Process task queue
    processed = process_queue()
    log(f"Processed {processed} tasks this cycle")
    
    # 2. Cleanup old tasks
    data = load_queue()
    cleanup_old_tasks(data)
    
    # 3. Print summary
    summary = queue_summary()
    log(summary)
    
    elapsed = time.time() - start_time
    log(f"Cycle complete in {elapsed:.1f}s")
    log("=" * 60)
    
    # Return summary for cron agent
    print(f"\nSUMMARY:\n{summary}")

if __name__ == "__main__":
    main()