"""Safe local error metadata, excluding exception text, SQL and local variables."""
from datetime import datetime,timezone
from pathlib import Path
import sqlite3


def error_details(exc,workspace):
    root=Path(workspace).resolve()
    result={'created_at':datetime.now(timezone.utc).isoformat(),'exception_type':type(exc).__name__,
        'automatic_post_retry':False,'frames':[]}
    if isinstance(exc,sqlite3.Error):
        result['sqlite_errorcode']=getattr(exc,'sqlite_errorcode',None)
        result['sqlite_errorname']=getattr(exc,'sqlite_errorname',None)
        code=getattr(exc,'sqlite_errorcode',None)
        primary=(code & 255) if isinstance(code,int) else None
        result['category']={sqlite3.SQLITE_BUSY:'database_busy',sqlite3.SQLITE_LOCKED:'database_locked',
            sqlite3.SQLITE_READONLY:'database_readonly',sqlite3.SQLITE_FULL:'disk_full',
            sqlite3.SQLITE_CANTOPEN:'database_cannot_open',sqlite3.SQLITE_IOERR:'disk_io_error',
            sqlite3.SQLITE_CORRUPT:'database_corrupt'}.get(primary,'sqlite_error')
    tb=exc.__traceback__
    while tb:
        path=Path(tb.tb_frame.f_code.co_filename).resolve()
        if path.is_relative_to(root):
            result['frames'].append({'file':str(path.relative_to(root)),'line':tb.tb_lineno,
                'function':tb.tb_frame.f_code.co_name})
        tb=tb.tb_next
    return result
