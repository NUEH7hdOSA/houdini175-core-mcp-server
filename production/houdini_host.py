"""Can this computer run the Houdini jobs?  Answered without starting anything, on any operating system.

The server itself needs only Python: estimates, file checks and the tools that make shapes without Houdini work
everywhere.  Jobs that start Houdini need Windows with Houdini Core 17.5.460 in its standard folder.
Python 3 (parent)."""
import json
import os
import pathlib

HFS = pathlib.Path(os.environ.get('ProgramFiles') or r'C:\Program Files') / 'Side Effects Software' / 'Houdini 17.5.460'

# Tools that start Houdini when they run; every other tool works on any computer.
HOUDINI_TOOLS = ('sop_graph_job', 'cop2_soil_job', 'textured_soil_job', 'inspect_assembly', 'hip_inspect_job',
                 'hip_edit_job', 'hip_rig_job', 'cloth_motion_job', 'water_job', 'assembly_job', 'assembly_controls_job',
                 'hda_library_job')

ACTIONS = {
    'ready': 'None.',
    'not_windows': 'Tools that start Houdini need this server to run on Windows with Houdini Core 17.5.460. The '
                   'other tools work here: estimate and save the requests, and run the jobs on that computer.',
    'houdini_missing': 'Houdini Core 17.5.460 is not in its standard folder under Program Files. The user installs '
                       'it there; no restart is needed. The other tools work without it.',
}


class HoudiniUnavailable(Exception):
    """A job that needs Houdini was asked for on a computer that cannot run it."""

    def __init__(self, state):
        Exception.__init__(self, state)
        self.state = state


def host_state(os_name=None, hfs=None):
    if (os.name if os_name is None else os_name) != 'nt':
        return 'not_windows'
    return 'ready' if ((HFS if hfs is None else hfs) / 'bin' / 'hython.exe').is_file() else 'houdini_missing'


def require_houdini():
    state = host_state()
    if state != 'ready':
        raise HoudiniUnavailable(state)


def status(state=None):
    state = host_state() if state is None else state
    return {'jobs_can_run': state == 'ready', 'state': state, 'action': ACTIONS[state],
            'tools_that_start_houdini': list(HOUDINI_TOOLS)}


def refusal_text(failure, tool):
    return json.dumps({'error': 'houdini_unavailable', 'state': failure.state, 'tool': tool,
                       'action': ACTIONS[failure.state], 'started_houdini': False,
                       'retry': 'Calling again changes nothing until the action above is done. No job was counted.'},
                      allow_nan=False)


def start_note(state):
    """For the initialize instructions, only where the jobs cannot run; short, because clients cut the text."""
    return '' if state == 'ready' else 'No Houdini here: *_job tools and inspect_assembly are refused. '


def mark_tools(catalog, state):
    """Where the jobs cannot run, the tools that need Houdini say so at the start of their description."""
    if state != 'ready':
        for tool in catalog:
            if tool['name'] in HOUDINI_TOOLS:
                tool['description'] = 'NOT AVAILABLE ON THIS COMPUTER (%s). ' % state + tool['description']
    return catalog
