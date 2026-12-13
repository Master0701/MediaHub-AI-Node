import unittest
from unittest.mock import Mock, patch

from windows_compute_node.plugins.installer import ComputePluginInstaller
from windows_compute_node.runtime_support import voice_install_control as control
from windows_compute_node.runtime_support import voice_models as models
from windows_compute_node.runtime_support import voice_runtime as runtime


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.installer = Mock(spec=ComputePluginInstaller)
        self.args = dict(
            runtime_root="root",
            managed_python="python",
            archives={},
            sources={},
            cuda=False,
            voice="jarvis-high",
            approved=True,
            node_stopped=True,
            license_ack=models.ACK,
        )

    def prepare(self, **changes):
        return control.prepare_local(self.installer, "package", **{**self.args, **changes})

    def test_cpu_delegation(self):
        result = self.prepare()
        self.assertEqual(result["plan"]["preferred_voice"], "jarvis-high")
        self.assertFalse(result["plan"]["preferred_voice_applied"])
        self.assertFalse(result["production_ready"])
        self.installer.prepare_voice_dev_bundle.assert_called_once()
        self.installer.bind_voice_dev_bundle.assert_not_called()

    def test_approval_and_stop(self):
        for kw in ({"approved": False}, {"node_stopped": False}, {"approved": 1}):
            with self.assertRaises(ValueError):
                self.prepare(**kw)
        self.installer.prepare_voice_dev_bundle.assert_not_called()

    def test_ack_required(self):
        with self.assertRaises(ValueError):
            self.prepare(license_ack=None)
        self.installer.prepare_voice_dev_bundle.assert_not_called()

    def test_cpu_rejects_cuda(self):
        with self.assertRaises(ValueError):
            self.prepare(cuda_wheels={})
        self.installer.prepare_voice_dev_bundle.assert_not_called()

    def test_cuda_requires_inputs(self):
        with self.assertRaises(ValueError):
            self.prepare(cuda=True)
        self.installer.prepare_voice_dev_bundle.assert_not_called()

    def test_wrong_cuda_ack(self):
        with self.assertRaises(ValueError):
            self.prepare(cuda=True, cuda_wheels={"wheel": "path"}, cuda_ack="wrong")
        self.installer.prepare_voice_dev_bundle.assert_not_called()

    def test_cuda_delegation(self):
        self.prepare(
            cuda=True,
            cuda_wheels={"wheel": "path"},
            cuda_ack=runtime.CUDA_ACK,
            voice="jarvis-medium",
        )
        self.assertEqual(
            self.installer.prepare_voice_dev_bundle.call_args.kwargs["cuda_wheels"],
            {"wheel": "path"},
        )

    def test_progress_and_failure(self):
        stages = []
        self.installer.prepare_voice_dev_bundle.side_effect = RuntimeError("failed")
        with self.assertRaises(RuntimeError):
            self.prepare(progress=stages.append)
        self.assertEqual(stages, ["preparing_private_bundle", "failed"])

    def test_invalid_selection(self):
        with self.assertRaises(ValueError):
            self.prepare(voice="unknown")
        self.installer.prepare_voice_dev_bundle.assert_not_called()

    def test_progress_observer_cannot_interrupt(self):
        callback = Mock(side_effect=RuntimeError("observer"))
        self.assertEqual(self.prepare(progress=callback)["events"][-1], "prepared_not_activated")

    def test_release_approval(self):
        with self.assertRaises(ValueError):
            control.release_local(self.installer, runtime_root="root")
        self.installer.release_voice_dev_bundle.assert_not_called()

    def test_release_retention(self):
        control.release_local(self.installer, runtime_root="root", approved=True, node_stopped=True)
        self.installer.release_voice_dev_bundle.assert_called_once_with(
            runtime_root="root", approved=True, node_stopped=True, remove_unused=False
        )
        self.installer.unbind_voice_dev_bundle.assert_not_called()

    def test_preview_ownership(self):
        with patch.object(control.manager, "inventory", return_value={"owners": []}) as inventory:
            self.assertFalse(control.removal_preview("root")["individual_model_removal"])
        inventory.assert_called_once_with("root", verify_ownership=True)
