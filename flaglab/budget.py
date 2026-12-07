"""Transactional, conservative estimated-spend ledger shared by local batches."""
import math
import sqlite3
import uuid
from pathlib import Path


class BudgetExceeded(RuntimeError):
    pass


class BudgetLedger:
    def __init__(self,path,limit_usd):
        if not math.isfinite(limit_usd) or not 0<limit_usd<=100:
            raise ValueError('Budget must be between $0 and $100')
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.limit=round(limit_usd*1_000_000)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS charges (id TEXT PRIMARY KEY, micros INTEGER NOT NULL, state TEXT NOT NULL)')

    def connect(self): return sqlite3.connect(self.path,timeout=10)

    def reserve(self,usd):
        if not math.isfinite(usd) or usd<=0: raise ValueError('Invalid reservation')
        amount=math.ceil(usd*1_000_000)
        identifier=uuid.uuid4().hex
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            used=db.execute('SELECT COALESCE(SUM(micros),0) FROM charges').fetchone()[0]
            if used+amount>self.limit:
                raise BudgetExceeded('Estimated spending limit reached before sending request')
            db.execute('INSERT INTO charges VALUES (?,?,?)',(identifier,amount,'reserved'))
        return identifier

    def settle(self,identifier,usd):
        if not math.isfinite(usd) or usd<0: raise ValueError('Invalid usage charge')
        with self.connect() as db:
            cursor=db.execute("UPDATE charges SET micros=?,state='spent' WHERE id=? AND state='reserved'",
                              (math.ceil(usd*1_000_000),identifier))
            if cursor.rowcount!=1: raise ValueError('Unknown/already settled reservation')

    def summary(self):
        with self.connect() as db:
            totals=dict(db.execute('SELECT state,SUM(micros) FROM charges GROUP BY state'))
        return dict(estimated_spent_usd=totals.get('spent',0)/1e6,
                    reserved_usd=totals.get('reserved',0)/1e6,
                    limit_usd=self.limit/1e6)
