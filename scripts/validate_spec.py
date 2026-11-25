#!/usr/bin/env python3
"""Offline specification checks only; no service code, installs or network calls."""
from pathlib import Path
import hashlib
from datetime import datetime
import hmac
import importlib.metadata
import json
import re
import sys
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
failures = []
counts = {}
def check(condition, message):
    if not condition:
        failures.append(message)
def reject_constant(value):
    raise ValueError('Nonfinite JSON number: '+value)
def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key: '+key)
        result[key] = value
    return result
def read_json(path):
    return json.loads(path.read_text(), object_pairs_hook=unique_object, parse_constant=reject_constant)
def no_network(uri):
    raise RuntimeError('External reference forbidden: '+uri)
try:
    import jsonschema
    from jsonschema import Draft202012Validator, FormatChecker, RefResolver
except ImportError:
    print('BLOCKED: installed Python jsonschema with Draft202012Validator is required; do not install packages for this task.', file=sys.stderr)
    raise SystemExit(2)

format_checker = FormatChecker()
@format_checker.checks('date-time', raises=(ValueError, TypeError))
def strict_rfc3339(value):
    # Optional jsonschema format extras are absent on the validation host.
    # This explicit Pulse profile uses UTC/offset RFC3339 without leap seconds.
    if not isinstance(value, str):
        return True
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})', value):
        return False
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return parsed.tzinfo is not None

schemas = {p.name: read_json(p) for p in sorted((ROOT/'contracts/schemas').glob('*.schema.json'))}
registry = {schema['$id']:schema for schema in schemas.values()}
counts['schemas'] = len(schemas)
for name, schema in schemas.items():
    try:
        Draft202012Validator.check_schema(schema)
    except Exception as exc:
        failures.append(name+': invalid schema: '+str(exc))

manifest = read_json(ROOT/'contracts/examples/manifest.json')
seen = set()
counts['valid_accepted'] = counts['invalid_rejected'] = 0
for entry in manifest:
    check(set(entry)=={'file','schema','expected','purpose'}, 'Invalid manifest keys')
    check(entry['file'] not in seen, 'Duplicate fixture entry '+entry['file'])
    seen.add(entry['file'])
    path = ROOT/'contracts/examples'/entry['file']
    check(path.is_file(), 'Missing fixture '+str(path))
    check(entry['schema'] in schemas, 'Missing schema '+entry['schema'])
    if not path.is_file() or entry['schema'] not in schemas:
        continue
    schema = schemas[entry['schema']]
    resolver = RefResolver.from_schema(schema, store=registry, handlers={'https':no_network,'http':no_network})
    validator = Draft202012Validator(schema, resolver=resolver, format_checker=format_checker)
    try:
        data = read_json(path)
        errors = list(validator.iter_errors(data))
        valid = not errors and len(path.read_bytes()) <= schema['x-contract']['maximum_encoded_bytes']
    except (ValueError, jsonschema.exceptions.RefResolutionError) as exc:
        valid = False
        errors = [exc]
    if entry['expected']=='accept':
        check(valid, entry['file']+': expected accept: '+'; '.join(str(e)[:250] for e in errors[:2]))
        counts['valid_accepted'] += int(valid)
    elif entry['expected']=='reject':
        check(not valid, entry['file']+': expected rejection but accepted')
        counts['invalid_rejected'] += int(not valid)
    else:
        failures.append('Unknown fixture expectation '+entry['file'])
actual = {str(p.relative_to(ROOT/'contracts/examples')) for folder in ['valid','invalid'] for p in (ROOT/'contracts/examples'/folder).glob('*.json')}
check(seen==actual, 'Orphan/missing fixtures: '+str(sorted(seen^actual)))
for name in schemas:
    check(any(e['schema']==name and e['expected']=='accept' for e in manifest), 'Schema has no positive fixture: '+name)
    check(any(e['schema']==name and e['expected']=='reject' for e in manifest), 'Schema has no negative fixture: '+name)
counts['signing_vectors'] = 0
for slug, prefix in [('heartbeat',b'PULSE-HB-V1\nPOST\n/v1/heartbeats\n'),('heartbeat-ack',b'PULSE-ACK-V1\n')]:
    vector = read_json(ROOT/f'contracts/examples/{slug}-signing-vector.json')
    data = read_json(ROOT/'contracts/examples'/vector['fixture'])
    body = json.dumps({k:v for k,v in data.items() if k!='mac'},sort_keys=True,separators=(',',':'),ensure_ascii=True).encode('ascii')
    raw = prefix+body
    actual_mac = hmac.new(bytes.fromhex(vector['test_key_hex']),raw,hashlib.sha256).hexdigest()
    check(raw.hex()==vector['signed_bytes_hex'], slug+': signing bytes mismatch')
    check(actual_mac==vector['expected_mac']==data['mac'], slug+': HMAC mismatch')
    changed = raw+b' '
    check(not hmac.compare_digest(hmac.new(bytes.fromhex(vector['test_key_hex']),changed,hashlib.sha256).hexdigest(),data['mac']), slug+': tamper not rejected')
    counts['signing_vectors'] += 1
# Verify ACK request digest, not just MAC syntax.
hb = read_json(ROOT/'contracts/examples/valid/heartbeat.json')
ack = read_json(ROOT/'contracts/examples/valid/heartbeat-ack.json')
check(ack['request_digest']=='sha256:'+hashlib.sha256(json.dumps(hb,sort_keys=True,separators=(',',':')).encode('ascii')).hexdigest(), 'ACK request digest mismatch')
# Check deterministic fingerprint/message/key/digest relationships in the linked fixtures.
def sha(value):
    return 'sha256:'+hashlib.sha256(value).hexdigest()
incident = read_json(ROOT/'contracts/examples/valid/incident.json')
outbox = read_json(ROOT/'contracts/examples/valid/outbox-record.json')
request = read_json(ROOT/'contracts/examples/valid/transport-request.json')
attempt = read_json(ROOT/'contracts/examples/valid/delivery-attempt.json')
check(incident['fingerprint']==sha(('pulse-fp-v1\n'+incident['host_id']+'\n'+incident['service_id']+'\n'+incident['condition_class']+'\n'+incident['scope_id']).encode()), 'Fingerprint vector mismatch')
check(outbox['notification_key']==sha(f"pulse-notify-v1\n{outbox['episode_id']}\n{outbox['route_id']}\n{outbox['kind']}\n{outbox['slot']}".encode()), 'Notification key vector mismatch')
check(outbox['payload_digest']==sha(outbox['message'].encode()), 'Payload digest vector mismatch')
check(request['notification_key']==outbox['notification_key'] and request['payload_digest']==outbox['payload_digest'], 'Linked transport key mismatch')
def transport_request_digest(envelope):
    return sha(json.dumps(envelope, sort_keys=True, separators=(',', ':')).encode('utf-8'))
check(attempt['request_digest']==transport_request_digest(request), 'Request digest vector mismatch')
check(hb['artifact_digest']==sha((ROOT/'contracts/examples/valid/pulse-artifact.json').read_bytes()), 'Artifact digest vector mismatch')
check(hb['active_summaries'][0]['origin_key']==outbox['notification_key'] and hb['active_summaries'][0]['fingerprint']==incident['fingerprint'], 'Heartbeat origin key vector mismatch')
# Offline vector for a second allowed attempt. Vary only the attempt reference
# to detect a digest that accidentally drops it when building the audit record.
retry_request = dict(request, attempt_ref='delivery-attempt:sample-2')
expected_retry_digest = 'sha256:004bfd796b912ab926e4c6b2569ac155402d342d8d370a3787154c3b0494baf9'
check(retry_request['notification_key'] == outbox['notification_key']
      and sha(retry_request['message'].encode('utf-8')) == retry_request['payload_digest'] == outbox['payload_digest'],
      'Retry changed notification identity or payload digest')
check(transport_request_digest(retry_request) == expected_retry_digest != attempt['request_digest'],
      'Retry request digest must bind its distinct attempt_ref')
counts['identity_digest_checks'] = 9
# Semantic checks for the inventory fixtures. The profile table below describes
# the two mock sources in these examples. Production profiles qualify separately.
fixture_profile_stages = {
    'spine-tickerd-legacy-1': ('FILE', {'scheduling'}),
    'service-route-assessment-v1': ('FILE', {'scheduling', 'dispatch', 'provider'}),
}
def inventory_error(config):
    bindings = {b['check_id']: b for b in config['source_bindings']}
    if len(bindings) != len(config['source_bindings']):
        return 'DUPLICATE_CHECK_ID'
    routes = config['service_routes']
    if len({route['service_id'] for route in routes}) != 1:
        return 'MIXED_SERVICE_INVENTORY'
    if len({route['route_id'] for route in routes}) != len(routes):
        return 'DUPLICATE_ROUTE'
    check_routes = {}
    for route in routes:
        for stage, check_id in route['stage_sources'].items():
            if check_id is None:
                continue
            binding = bindings.get(check_id)
            if binding is None or not binding['required']:
                return 'UNBOUND_OR_OPTIONAL_CHECK'
            allowed = fixture_profile_stages.get(binding['profile_id'])
            if not allowed or binding['source_kind'] != allowed[0] or stage not in allowed[1]:
                return 'UNSUPPORTED_STAGE_SOURCE'
            if check_routes.setdefault(check_id, route['route_id']) != route['route_id']:
                return 'AMBIGUOUS_ROUTE_SOURCE'
    return None

config_dir = ROOT / 'contracts/examples/valid'
for config_path in sorted(config_dir.glob('runtime-config*.json')):
    config = read_json(config_path)
    if config['component'] == 'monitor':
        check(inventory_error(config) is None, config_path.name + ': invalid service inventory fixture')

inventory = read_json(config_dir / 'runtime-config.two-routes.json')
route_a, route_b = inventory['service_routes']
base_bindings = inventory['source_bindings']
def modified_stages(route, **changes):
    return dict(route, stage_sources={**route['stage_sources'], **changes})
inventory_negatives = [
    ('DUPLICATE_CHECK_ID', dict(inventory, source_bindings=base_bindings + [dict(base_bindings[-1], source_path='/different/file')])),
    ('MIXED_SERVICE_INVENTORY', dict(inventory, service_routes=[route_a, dict(route_b, service_id='second-service')])),
    ('DUPLICATE_ROUTE', dict(inventory, service_routes=[route_a, dict(route_b, route_id=route_a['route_id'])])),
    ('UNBOUND_OR_OPTIONAL_CHECK', dict(inventory, service_routes=[modified_stages(route_a, provider='absent.check'), route_b])),
    ('UNBOUND_OR_OPTIONAL_CHECK', dict(inventory, source_bindings=[dict(b, required=False) if b['check_id']=='service.delivery-b' else b for b in base_bindings])),
    ('UNSUPPORTED_STAGE_SOURCE', dict(inventory, service_routes=[modified_stages(route_a, provider='spine.semantic'), route_b])),
    ('UNSUPPORTED_STAGE_SOURCE', dict(inventory, service_routes=[modified_stages(route_a, provider='gateway.ready'), route_b])),
    ('AMBIGUOUS_ROUTE_SOURCE', dict(inventory, service_routes=[route_a, modified_stages(route_b, dispatch='service.delivery-a')])),
]
inventory_schema = Draft202012Validator(schemas['runtime-config.schema.json'], format_checker=format_checker)
for expected_error, candidate in inventory_negatives:
    check(inventory_schema.is_valid(candidate), expected_error + ': vector should reach semantic admission')
    check(inventory_error(candidate) == expected_error, expected_error + ': wrong semantic admission result')
counts['inventory_semantic_negative_vectors'] = len(inventory_negatives)

# Cross-check a synthetic admitted MC03 positive source and the expected full
# MC03 output. Neither record proves a deployed source trustworthy or fresh.
producer_a = read_json(config_dir / 'delivery-capability.producer-a.json')
expected_output = read_json(config_dir / 'delivery-capability.a-known-b-missing.json')
expected_ids = [route['route_id'] for route in inventory['service_routes']]
check(producer_a['host_id'] == expected_output['host_id'] == inventory['host_id']
      and producer_a['subject'] == expected_output['subject'] == 'service'
      and producer_a['service_id'] == expected_output['service_id'] == route_a['service_id'],
      'Two-route capability vectors disagree on source host, service or subject')
check([row['route_id'] for row in producer_a['routes']] == [route_a['route_id']]
      and [row['route_id'] for row in expected_output['routes']] == expected_ids,
      'The expected full assessment must preserve B even when the producer reports only A')
check(expected_output['routes'][0] == producer_a['routes'][0]
      and producer_a['routes'][0]['capability'] == 'AVAILABLE'
      and expected_output['routes'][1]['capability'] == 'UNKNOWN'
      and expected_output['capability'] == 'PARTIAL', 'Incomplete source coverage yielded a false all-clear')
minimal_config = read_json(config_dir / 'runtime-config.json')
minimal_assessment = read_json(config_dir / 'delivery-capability.json')
artifact = read_json(config_dir / 'pulse-artifact.json')
check([row['route_id'] for row in minimal_assessment['routes']] == [r['route_id'] for r in minimal_config['service_routes']]
      and artifact['assessments'] == [minimal_assessment]
      and artifact['health']['service_delivery'] == minimal_assessment['capability'] == 'UNAVAILABLE',
      'Linked fatal scheduling fixture must cover every configured service route')
counts['inventory_link_checks'] = 4

# A policy revision or binding change cannot create a second CURRENT_STATUS
# slot for the same episode and logical route. Other notice kinds have their own rules.
status = read_json(config_dir / 'routing-decision.current-status.json')
status_record = read_json(config_dir / 'outbox-record.current-status.json')
def permitted_slot(record):
    return record['kind'] != 'CURRENT_STATUS' or record['slot'] == 0

def notice_key(record):
    return sha(f"pulse-notify-v1\n{record['episode_id']}\n{record['route_id']}\n{record['kind']}\n{record['slot']}".encode())

check(permitted_slot(status) and permitted_slot(status_record)
      and status['episode_id'] == status_record['episode_id'] and status_record['route_id'] in status['selected_routes']
      and status_record['notification_key'] == notice_key(status_record), 'First CURRENT_STATUS slot or key differs from its fixture')
check(notice_key(dict(status_record, policy_digest='sha256:'+'b'*64)) == status_record['notification_key'],
      'Rebinding the same logical route must collide with the consumed CURRENT_STATUS key')
check(not permitted_slot(dict(status, slot=1)) and not permitted_slot(dict(status_record, slot=1))
      and permitted_slot(dict(status_record, kind='UPDATE', slot=1)), 'CURRENT_STATUS slot rule must apply only to this kind')
counts['current_status_slot_checks'] = 3

# Markdown local links and explicit/generated anchors (no network check).
markdown = sorted(ROOT.rglob('*.md'))
link_count = 0
for path in markdown:
    text = path.read_text()
    check(not any(line.rstrip()!=line for line in text.splitlines()), str(path.relative_to(ROOT))+': trailing whitespace')
    for target in re.findall(r'(?<!!)\[[^\]]*\]\(([^)]+)\)',text):
        if re.match(r'^[a-zA-Z]+:',target):
            continue
        target = target.strip('<>')
        target_path, _, anchor = target.partition('#')
        resolved = (path.parent/unquote(target_path)).resolve() if target_path else path
        check(resolved.exists(), str(path.relative_to(ROOT))+': broken link '+target)
        if anchor and resolved.is_file() and resolved.suffix=='.md':
            contents = resolved.read_text()
            anchors = set(re.findall(r'<a id="([^"]+)"',contents))
            for heading in re.findall(r'^#+\s+(.+)$',contents,re.M):
                slug = re.sub(r'[^\w\- ]','',heading.lower()).replace(' ','-')
                anchors.add(slug)
            check(unquote(anchor) in anchors, str(path.relative_to(ROOT))+': broken anchor '+target)
        link_count += 1
counts['markdown_files'] = len(markdown)
counts['local_links'] = link_count
trace = (ROOT/'specs/TRACEABILITY.md').read_text()
for prefix,n,width in [('R',25,2),('F',23,2)]:
    for i in range(1,n+1):
        identifier=f'{prefix}{i:0{width}d}'
        check(re.search(r'\| '+identifier+r' \|',trace) is not None,'Missing trace row '+identifier)
for folder,prefix,n in [('leaves','L',10),('interfaces','I',15),('conformance','C',25)]:
    text='\n'.join(p.read_text() for p in (ROOT/'specs'/folder).glob('*.md'))
    for i in range(1,n+1):
        check(f'{prefix}{i:02d}' in text,'Missing inventory '+f'{prefix}{i:02d}')
check(len(schemas)==20,'Unexpected contract inventory size')
check({s['x-contract']['stable_id'] for s in schemas.values()}=={f'MC{i:02d}' for i in range(1,21)},'Contract ID coverage mismatch')
report={'result':'PASS' if not failures else 'FAIL','python':sys.version.split()[0],'jsonschema':importlib.metadata.version('jsonschema'),'counts':counts,'failures':failures,'scope':'Offline schema/fixture/signing-vector/link/inventory checks only; not runtime conformance or independent review.'}
print(json.dumps(report,indent=2))
raise SystemExit(bool(failures))
