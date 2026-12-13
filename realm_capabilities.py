"""Realm-local optional feature discovery; no game mutations or secret exposure."""
import os
import json
from pathlib import Path
import threading
import time

from armory import read_inventory_sql
from connection import schema
from mysql_access import DatabaseError

FEATURES=('chronicles','live-world','transactions','guild-tax','combat-dashboard')
TABLES={'transactions':{'transaction_journal'},'guild-tax':{'guild_tax_attempt','guild_tax_deposit'}}
SQL_PREFIX="""SET SESSION TRANSACTION READ ONLY;
SET SESSION MAX_EXECUTION_TIME=3000;
START TRANSACTION READ ONLY;
SELECT JSON_OBJECT('kind','meta','read_only',@@SESSION.transaction_read_only);
"""


class RealmCapabilities:
    def __init__(self, root, bot_monitor, transaction_monitoring, combat_dashboard, reader=read_inventory_sql):
        self.root=Path(root);self.bot=bot_monitor;self.transactions=transaction_monitoring;self.combat=combat_dashboard
        self.reader=reader;self.lock=threading.Lock();self.tables=None;self.checked=0
        self.config={}
        path=self.root/'realm-capabilities.json'
        if path.is_file():
            try:
                data=json.loads(path.read_text())
                if not isinstance(data,dict) or set(data)-set(FEATURES) or any(type(v) is not bool for v in data.values()):
                    raise ValueError
                # False explicitly disables a tab; true never claims a missing module is active.
                self.config=data
            except (OSError,ValueError,TypeError):
                self.config={}

    def table_probe(self):
        with self.lock:
            if time.monotonic()-self.checked<30 and self.checked:return self.tables
            self.checked=time.monotonic()
            try:
                db=schema('characters')
                names=','.join("'"+t+"'" for t in sorted(set.union(*TABLES.values())))
                sql=SQL_PREFIX+f"SELECT JSON_OBJECT('table',TABLE_NAME) FROM information_schema.TABLES WHERE TABLE_SCHEMA='{db}' AND TABLE_NAME IN ({names}); COMMIT;"
                self.tables={row['table'] for row in self.reader(sql)}
            except (DatabaseError,OSError,ValueError,TypeError,KeyError):
                self.tables=None
            return self.tables

    def get(self):
        tables=self.table_probe()
        result={}
        live_configured=bool(getattr(self.bot,'directory',None))
        def add(key,state,visible,reason):
            if self.config.get(key) is False:state,visible,reason='hidden',False,'Hidden by this realm’s navigation policy.'
            result[key]={'state':state,'visible':bool(visible),'reason':reason}
        try:live_available=live_configured and Path(self.bot.directory).is_dir()
        except OSError:live_available=False
        add('live-world','configured' if live_available else 'unavailable' if live_configured else 'unconfigured',live_configured,
            'Exporter configured.' if live_available else 'Configured exporter directory is unavailable.' if live_configured else 'Bot Monitor exporter is not configured.')
        # A ledger may be readable without administrator configuration. Never expose a key or path.
        transaction_configured=(self.root/'transaction-journal.json').is_file()
        guild_configured=(self.root/'.guild-tax-admin.json').is_file()
        for key,configured in (('transactions',transaction_configured),('guild-tax',guild_configured)):
            if tables is None:
                add(key,'unavailable',configured or self.config.get(key) is True,'Database capability check unavailable.')
            elif TABLES[key]<=tables:
                add(key,'available',True,'Required ledger tables are present.')
            else:
                add(key,'unsupported',False,'Required server module ledger tables are unavailable.')
        if os.environ.get('JOURNEY_HUB_CHRONICLES_REALM', os.environ.get('CHRONICLES_REALM')) in ('2', '3'):
            add('chronicles','configured',True,'Chronicles is configured. Check the board for current coverage.')
        combat_enabled=getattr(self.combat,'enabled',False) is True
        add('combat-dashboard','configured' if combat_enabled else 'unconfigured',combat_enabled,
            'Combat Monitor exporter configured.' if combat_enabled else 'Combat Monitor exporter is not configured.')
        return {'schema':1,'features':result}
