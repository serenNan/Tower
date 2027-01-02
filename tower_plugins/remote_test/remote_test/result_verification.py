"""Mac 独立核验受限附件、完整来源身份及 pytest 分类。"""
from . import attachments, client, manifest, protocol, reporting


def verify(result, expected):
    identity = {key: expected[key] for key in ('request_id', *protocol.DIGESTS) if key in expected}
    if result.get('code') not in protocol.TEST_RESULTS:
        identity = {'request_id': expected['request_id']}
    protocol.validate(result, expected=identity)
    if result['code'] not in protocol.TEST_RESULTS:
        return result
    try:
        descriptors = result.get('attachments', {})
        if not {'manifest', 'report'} <= descriptors.keys():
            raise ValueError('缺完整 manifest/report 附件')
        values, total = {}, 0
        for name in ('manifest', 'report'):
            descriptor = descriptors[name]
            size, count = descriptor['size'], descriptor['pages']
            if (descriptor.get('name') != name or type(size) is not int
                    or not 0 <= size <= attachments.LIMIT or type(count) is not int
                    or count != max(1, (size + attachments.PAGE_SIZE - 1) // attachments.PAGE_SIZE)):
                raise ValueError('附件描述符超限或无效')
            total += size
            if total > attachments.TOTAL_LIMIT:
                raise ValueError('附件总量超限')
            pages = [client.attachment(expected['request_id'], name, page) for page in range(count)]
            values[name] = attachments.assemble(pages, descriptor)
        source = values['manifest']
        if (manifest.digest(source) != expected['identity_digest']
                or manifest.digest(source['files']) != expected['content_digest']):
            raise protocol.ProtocolError('identity_mismatch', '完整 manifest 身份不符')
        if values['report'].get('request_id') != expected['request_id']:
            raise protocol.ProtocolError('identity_mismatch', '报告 request_id 不符')
        if values['report'].get('target') != expected.get('test'):
            raise protocol.ProtocolError('identity_mismatch', '报告目标与请求不符')
        classification = reporting.classify(values['report'], result['pytest_exit_code'],
                                             target=expected['test'])
        if classification['code'] != result['code']:
            raise ValueError('Windows 分类与独立报告分类不符')
        return {**result, 'verified_complete': True}
    except protocol.ProtocolError:
        raise
    except (ValueError, TypeError, KeyError) as error:
        return {**result, 'code': 'report_invalid', 'ok': False, 'reason': str(error)}
