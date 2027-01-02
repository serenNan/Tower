"""尚未关窗的 prepare 失败补偿；无法确认源身份时保持保号，不猜测。"""
import tower_app.features.sessions.session_evidence as park_evidence
import tower_app.features.sessions.session_live as park_live
import tower_plugins.parking.park_store as ps


def unprepare(park_id):
    job = ps.read_job(park_id)
    if not job.get('prepared') or job.get('closed'):
        return
    meta = ps.load(park_id)[0]
    origin = meta['origin']
    live = park_live.pane_agent(origin['pane'])
    if any(str(live.get(k) or '') != str(origin.get(k) or '') for k in ('session', 'runtime', 'cwd')):
        return
    ok, _ = park_evidence.check_identity(origin['transcript'], origin['session'], origin['cwd'], origin['runtime'])
    if not ok:
        return
    import tower_plugins.parking.park_chain as park_chain
    try:
        park_chain._tasks('park-unprepare', '--park-id', park_id, '--generation', meta['generation'],
                          '--expect-pane', origin['pane'])
    except Exception as exc:
        job['rollback_warning'] = str(exc)
    else:
        job.update(prepared=False, stage='verify')
    ps.write_job(park_id, job)
