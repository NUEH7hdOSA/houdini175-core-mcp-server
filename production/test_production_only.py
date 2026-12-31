"""Public candidate advertises only the three bundled production tools."""
import unittest

from production_adapter import ProductionServer


class ProductionOnlyContract(unittest.TestCase):
    def setUp(self):
        self.worker_calls = []
        self.server = ProductionServer(
            lambda name, args: self.worker_calls.append((name, args))
        )
        self.request("initialize", 1, {"protocolVersion": "2025-03-26"})
        self.request("notifications/initialized")

    def request(self, method, ident=None, params=None):
        message = {"jsonrpc": "2.0", "method": method}
        if ident is not None:
            message["id"] = ident
        if params is not None:
            message["params"] = params
        return self.server.handle(message)

    def test_list_only_contains_bundled_production_tools(self):
        tools = self.request("tools/list", 2)["result"]["tools"]
        self.assertCountEqual(
            [tool["name"] for tool in tools],
            ["sop_graph_job", "cop2_soil_job", "textured_soil_job", "hda_library_job", "list_import_files", "list_hip_files", "inspect_assembly", "hip_inspect_job", "hip_edit_job", "hip_rig_job", "cloth_motion_job", "server_status", "job_result", "sop_graph_estimate", "assembly_job", "assembly_estimate", "sop_graph_examples", "usage_guide", "tool_help", "run_batch", "session_library", "compare_skinned", "compare_rebind", "motion_check", "measurement_report", "clothes_check", "clothes_fit", "weights_check", "picture_compare", "picture_trace", "character_rig", "character_swap", "hair_locks", "section_loft", "parts_check", "expression_morphs", "uv_view", "assembly_controls_job", "review_open", "review_read", "review_edit", "review_carry", "review_export", "review_import", "mesh_untangle", "picture_fit", "variation_check", "mesh_deform", "array_changes", "skeleton_check", "picture_generate", "motion_contacts", "motion_view", "skin_update", "projection_check", "model_look", "cord_motion", "motion_sound"],
        )
        self.assertEqual(self.worker_calls, [])

    def test_labs_call_is_rejected_before_worker_dispatch(self):
        result = self.request(
            "tools/call", 3, {"name": "sidefx_labs_capabilities", "arguments": {}}
        )
        self.assertEqual(self.worker_calls, [])
        self.assertEqual(result["error"]["code"], -32602)
