"""Append-only JSONL with an integrity chain; records stay outside the worker."""
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from .protocol import canonical, digest


class RecordsError(ValueError):
    pass


class Recorder:
    def __init__(self, path):
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        self.file=os.fdopen(fd,'w',encoding='utf-8')
        self.events=[]
        self.previous='0'*64
        self.started=time.monotonic()

    def add(self, kind, **data):
        event=dict(sequence=len(self.events),kind=kind,data=json.loads(canonical(data)),
                   utc=datetime.now(timezone.utc).isoformat(),
                   elapsed=time.monotonic()-self.started,previous_hash=self.previous)
        event['hash']=digest(event)
        self.file.write(canonical(event)+'\n')
        self.file.flush()
        self.previous=event['hash']
        self.events.append(event)
        return event

    def close(self):
        if not self.file.closed:
            self.file.flush()
            os.fsync(self.file.fileno())
            self.file.close()


def read_events(path):
    previous='0'*64
    events=[]
    try:
        for i,line in enumerate(Path(path).read_text().splitlines()):
            event=json.loads(line)
            claimed=event.pop('hash')
            if event['sequence']!=i or event['previous_hash']!=previous or digest(event)!=claimed:
                raise RecordsError('Log integrity mismatch')
            event['hash']=claimed
            previous=claimed
            events.append(event)
    except (ValueError,KeyError,TypeError) as exc:
        raise RecordsError('Invalid or modified event log') from exc
    if not events or events[-1]['kind']!='run_end':
        raise RecordsError('Incomplete run: preserve log and classify as unknown')
    return events
