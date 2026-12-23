"""Read-only progress, no queue mutation and no model source in status."""
from pathlib import Path
import json,sys,os,time,datetime
ROOT=Path(__file__).resolve().parents[1]
jobs=ROOT/'runs'
path=jobs/sys.argv[1] if len(sys.argv)>1 else max(jobs.glob('*/workflow.json'),key=lambda p:p.stat().st_mtime).parent
def load(name,default):
    p=path/name
    return json.loads(p.read_text()) if p.is_file() else default
events=[]
if (path/'events.jsonl').is_file():
    for line in (path/'events.jsonl').read_text().splitlines():
        try:events.append(json.loads(line))
        except Exception:pass
result=load('result.json',{})
pid=load('process.json',{}).get('pid')
summary=dict(job=path.name,status=result.get('status','RUNNING' if pid and Path('/proc',str(pid)).exists() else 'UNKNOWN'),
             api=load('usage.json',{}),events=len(events))
if events:summary['last_event_age_s']=int(time.time()-datetime.datetime.fromisoformat(events[-1]['timestamp']).timestamp())
print(json.dumps(summary,ensure_ascii=False))
fields='event id name stage module index total modules revision gate mode count status count issues category categories passed scores peak_mm initial travel images positions frames device'.split()
for row in events[-int(os.environ.get('LINES_SHOW',6)):]:
    print(row['seq'],row['timestamp'][11:19],json.dumps({k:row[k] for k in fields if k in row},ensure_ascii=False))
if result:print(json.dumps(result,ensure_ascii=False)[:900])
