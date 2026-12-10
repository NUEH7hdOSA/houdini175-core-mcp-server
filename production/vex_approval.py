"""User approval of AI-written VEX before any worker starts (parent process only, Python 3).

Two ways to approve, both outside the AI's control:
- the MCP client shows the full VEX to the user (MCP elicitation) and the user accepts it;
- the user started this server with BOUNDED_MCP_VEX_AUTO_APPROVE=1 (no tool call can change this).
Anything else refuses the job before a worker starts.
"""
import os
import re

from vex_policy import approval_message, vex_digest, vex_nodes

AUTO_APPROVE_ENV = 'BOUNDED_MCP_VEX_AUTO_APPROVE'
ELICITATION_VERSIONS = ('2025-06-18', '2025-11-25')
SCHEMA = {'type': 'object', 'required': ['approve'],
          'properties': {'approve': {'type': 'boolean', 'title': 'Run this VEX',
                                     'description': 'Check only after reading the VEX code shown above.'}}}


class VexNotApproved(Exception):
    pass


def auto_approve_setting(environ=None):
    return (os.environ if environ is None else environ).get(AUTO_APPROVE_ENV) == '1'


def client_can_elicit(params):
    capabilities = params.get('capabilities') if isinstance(params, dict) else None
    return isinstance(capabilities, dict) and isinstance(capabilities.get('elicitation'), dict)


def approve_vex(graph, auto, can_elicit, ask):
    """Return an approval record, or raise VexNotApproved. ask(method, params) returns the client's reply or None."""
    if not vex_nodes(graph):
        return None
    digest = vex_digest(graph)
    if auto:
        return {'mode': 'auto_approved_by_server_setting', 'vex_sha256': digest}
    if not can_elicit or ask is None:
        raise VexNotApproved('This MCP client cannot show an approval prompt (no elicitation support), so the VEX '
                             'was not run. The user can allow VEX without prompts by starting the server with '
                             + AUTO_APPROVE_ENV + '=1.')
    reply = ask('elicitation/create', {'message': approval_message(graph), 'requestedSchema': SCHEMA})
    result = reply.get('result') if isinstance(reply, dict) else None
    content = result.get('content') if isinstance(result, dict) else None
    if (isinstance(result, dict) and result.get('action') == 'accept' and isinstance(content, dict)
            and content.get('approve') is True):
        return {'mode': 'approved_by_user', 'vex_sha256': digest}
    if reply is None:
        raise VexNotApproved('No approval arrived in time, so the VEX was not run.')
    raise VexNotApproved('The user did not approve the VEX, so it was not run. Nothing was cooked.')


def worker_vex_error(stderr):
    """The worker's own one-line VEX refusal (compile error or point budget), for the AI to fix its code."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: (VEX node [a-z][a-z0-9_]{0,23} .*)$', lines[-1]) if lines else None
    if not match:
        return None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900]


# HScript expressions (node_ops.expressions) follow the same rules with their own start-up setting.
HSCRIPT_AUTO_APPROVE_ENV = 'BOUNDED_MCP_HSCRIPT_AUTO_APPROVE'
HSCRIPT_SCHEMA = {'type': 'object', 'required': ['approve'],
                  'properties': {'approve': {'type': 'boolean', 'title': 'Use these HScript expressions',
                                             'description': 'Check only after reading the expressions shown above.'}}}


def hscript_auto_approve_setting(environ=None):
    return (os.environ if environ is None else environ).get(HSCRIPT_AUTO_APPROVE_ENV) == '1'


def approve_hscript(graph, auto, can_elicit, ask):
    """Return an approval record for the job's HScript expressions, or raise VexNotApproved."""
    from node_ops import expressions_to_approve, hscript_approval_message, hscript_digest
    if not expressions_to_approve(graph):
        return None
    digest = hscript_digest(graph)
    if auto:
        return {'mode': 'auto_approved_by_server_setting', 'hscript_sha256': digest}
    if not can_elicit or ask is None:
        raise VexNotApproved('This MCP client cannot show an approval prompt (no elicitation support), so the HScript '
                             'expressions were not used. The user can allow them without prompts by starting the server '
                             'with ' + HSCRIPT_AUTO_APPROVE_ENV + '=1.')
    reply = ask('elicitation/create', {'message': hscript_approval_message(graph), 'requestedSchema': HSCRIPT_SCHEMA})
    result = reply.get('result') if isinstance(reply, dict) else None
    content = result.get('content') if isinstance(result, dict) else None
    if (isinstance(result, dict) and result.get('action') == 'accept' and isinstance(content, dict)
            and content.get('approve') is True):
        return {'mode': 'approved_by_user', 'hscript_sha256': digest}
    if reply is None:
        raise VexNotApproved('No approval arrived in time, so the HScript expressions were not used.')
    raise VexNotApproved('The user did not approve the HScript expressions, so nothing was cooked.')
