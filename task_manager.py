#!/usr/bin/env python3
"""
Task Queue Manager CLI
======================
Used by the AI (me) to add/manage tasks from Discord conversations.
Also works standalone for manual use.

Commands:
  add <prompt> [--type chat|research|code|analyze|creative|image] [--priority 1-15]
  list
  status
  result <task_id>
  clear
"""
import json, sys, os, time, argparse

BASE = "/home/z/my-project"
QUEUE_FILE = f"{BASE}/autonomous_queue.json"
RESULTS_DIR = f"{BASE}/agent_results"

def load():
    try:
        with open(QUEUE_FILE) as f:
            return json.load(f)
    except:
        return {"tasks": [], "stats": {"total": 0, "done": 0, "failed": 0}}

def save(data):
    with open(QUEUE_FILE, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def add_task(prompt, task_type="chat", priority=5, source="discord"):
    data = load()
    task_id = str(int(time.time() * 1000))[-6:]
    task = {
        "id": task_id,
        "type": task_type,
        "prompt": prompt,
        "priority": min(15, max(1, priority)),
        "status": "pending",
        "result": None,
        "error": None,
        "source": source,
        "created": time.time(),
        "retries": 0,
    }
    data["tasks"].append(task)
    data["stats"]["total"] += 1
    save(data)
    return task

def get_status():
    data = load()
    by_s = {}
    for t in data["tasks"]:
        s = t["status"]
        by_s[s] = by_s.get(s, 0) + 1
    pending = [t for t in data["tasks"] if t["status"] == "pending"]
    pending.sort(key=lambda t: (-t["priority"], t["created"]))
    recent = sorted(data["tasks"], key=lambda t: t.get("created", 0), reverse=True)[:10]
    return {
        "counts": by_s,
        "stats": data["stats"],
        "pending": pending,
        "recent": recent,
    }

def get_result(task_id):
    """Get full result for a completed task."""
    result_file = f"{RESULTS_DIR}/{task_id}_result.txt"
    try:
        with open(result_file) as f:
            return f.read()
    except:
        data = load()
        for t in data["tasks"]:
            if t["id"] == task_id:
                return t.get("result", "No result")
        return "Task not found"

def clear_done():
    """Remove all completed/failed tasks."""
    data = load()
    before = len(data["tasks"])
    data["tasks"] = [t for t in data["tasks"] if t["status"] in ("pending", "running")]
    save(data)
    return before - len(data["tasks"])

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Task Queue Manager")
    sub = parser.add_subparsers(dest="cmd")
    
    # add
    p_add = sub.add_parser("add")
    p_add.add_argument("prompt", help="Task prompt")
    p_add.add_argument("--type", "-t", default="chat", choices=["chat","research","code","analyze","creative","image"])
    p_add.add_argument("--priority", "-p", type=int, default=5)
    
    # list
    sub.add_parser("list")
    
    # status
    sub.add_parser("status")
    
    # result
    p_res = sub.add_parser("result")
    p_res.add_argument("task_id")
    
    # clear
    sub.add_parser("clear")
    
    args = parser.parse_args()
    
    if args.cmd == "add":
        task = add_task(args.prompt, args.type, args.priority)
        print(f"Task {task['id']} queued: {args.prompt[:60]}")
    elif args.cmd in ("list", "status"):
        st = get_status()
        print(f"Pending: {st['counts'].get('pending',0)} | Running: {st['counts'].get('running',0)} | Done: {st['counts'].get('done',0)} | Failed: {st['counts'].get('failed',0)}")
        print(f"Total: {st['stats']['done']}/{st['stats']['total']} completed")
        if st['pending']:
            print("\nPending tasks:")
            for t in st['pending'][:10]:
                print(f"  [{t['id']}] P{t['priority']} {t['type']}: {t['prompt'][:60]}")
        if st['recent']:
            print("\nRecent:")
            for t in st['recent'][:5]:
                icons = {"pending":"⏳","running":"🔄","done":"✅","failed":"❌"}
                print(f"  {icons.get(t['status'],'?')} [{t['id']}] {t['type']}: {t['prompt'][:60]}")
    elif args.cmd == "result":
        print(get_result(args.task_id))
    elif args.cmd == "clear":
        n = clear_done()
        print(f"Cleared {n} completed/failed tasks")
    else:
        parser.print_help()