#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile-only coherent N3 caller. No loading, firmware, or device I/O."""
from pathlib import Path
import re
import runpy
import subprocess
import tempfile

here = Path(__file__).resolve().parent
compat = runpy.run_path(str(here/"service-compat.py"))


def stage(vendor, soc, out):
    # Retain the two stock-facing exports. ACK does not supply listener
    # context. Never pass made-up data to the listener.
    dest = compat["stage"](vendor, soc, out, True)
    file = dest/"smcinvoke.c"
    text = file.read_text()

    def edit(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise ValueError("review N3 context "+old)
        text = text.replace(old, new)

    for name in compat["provider"]:
        decl, = re.findall(r"^extern int "+name+r"\([^;{}]+\);\n", text, re.M)
        edit(decl, "")
    include = "#include <linux/firmware/qcom/qcom_scm.h>"
    edit(include, include+"\n#include <linux/firmware/qcom/qcom_tzmem.h>")
    edit("static bool legacy_smc_call;\nstatic int invoke_cmd;\n", "")
    start = text.index("\tlegacy_smc_call = of_property_read_bool")
    end = text.index("\n\trc = smcinvoke_create_kthreads();", start)
    edit(text[start:end], """	if (of_property_read_bool(pdev->dev.of_node, "qcom,support-legacy_smc"))
		return -EOPNOTSUPP;
	if (!qcom_scm_is_available())
		return -EPROBE_DEFER;
	if (!qcom_tzmem_bridge_active())
		return -EOPNOTSUPP;
""")
    edit("if (!qtee_shmbridge_is_enabled())\n    return 0;",
         "if (!qcom_tzmem_bridge_active())\n    return -EOPNOTSUPP;")
    start = text.index("static int invoke_cmd_handler(")
    end = text.index("\n}", start)+2
    edit(text[start:end], """static int invoke_cmd_handler(int cmd, phys_addr_t in_paddr, size_t in_len,
			      phys_addr_t out_paddr, size_t out_len,
			      u64 *result, u64 *response)
{
	int ret;

	if (cmd == SMCINVOKE_CB_RSP_CMD)
		ret = qcom_scm_qtee_callback_response(out_paddr, out_len, result, response);
	else if (cmd == SMCINVOKE_INVOKE_CMD)
		ret = qcom_scm_qtee_invoke_smc(in_paddr, in_len, out_paddr, out_len,
					      result, response);
	else
		return -EINVAL;
	trace_invoke_cmd_handler(cmd, ret ? ~0ULL : *response, ret ? 0 : (s32)*result, ret);
	return ret;
}""")
    start = text.index("\tint ret, cmd = invoke_cmd, retry_count = 0;")
    end = text.index("\n}", start)
    edit(text[start:end], """	int ret, cmd = SMCINVOKE_INVOKE_CMD;
	u64 response_type, raw_result;
	struct file *arr_filp[OBJECT_COUNTS_MAX_OO] = {NULL};

	*progress = (struct smci_progress){};
	if (!in_buf_len || !out_buf_len || in_buf_len % PAGE_SIZE || out_buf_len % PAGE_SIZE)
		return -EINVAL;
	if (!in_shm || !out_shm || in_shm->paddr != in_paddr || out_shm->paddr != out_paddr ||
	    in_shm->vaddr != in_buf || out_shm->vaddr != out_buf ||
	    in_shm->size < in_buf_len || out_shm->size < out_buf_len)
		return -EINVAL;

	for (;;) {
		/* The upstream SCM layer handles busy responses. */
		ret = invoke_cmd_handler(cmd, in_paddr, in_buf_len, out_paddr, out_buf_len,
					 &raw_result, &response_type);
		if (cmd == SMCINVOKE_CB_RSP_CMD)
			release_filp(arr_filp, OBJECT_COUNTS_MAX_OO);
		if (ret)
			return ret;
		progress->accepted = true;
		if (response_type == SMCINVOKE_RESULT_INBOUND_REQ_NEEDED) {
			process_piggyback_cb_data(out_buf, out_buf_len);
			process_tzcb_req(out_buf, out_buf_len, arr_filp);
			cmd = SMCINVOKE_CB_RSP_CMD;
			continue;
		}
		if (response_type == QSEOS_RESULT_INCOMPLETE ||
		    response_type == QSEOS_RESULT_BLOCKED_ON_LISTENER)
			return -EOPNOTSUPP;
		if (response_type || (raw_result != (u32)raw_result &&
				      raw_result != (u64)(s32)raw_result))
			return -EPROTO;

		progress->complete = true;
		req->result = (s32)raw_result;
		if (req->result || !args_buf)
			return 0;
		return marshal_out_invoke_req(in_buf, in_buf_len, req, args_buf, context_type);
	}""")
    for removed in ("legacy_smc_call", "qtee_shmbridge_is_enabled(", "qtee_shmbridge_flush_shm_buf(",
                    "qtee_shmbridge_inv_shm_buf(", "qseecom_process_listener_from_smcinvoke("):
        assert removed not in text, removed
    text = runpy.run_path(str(here/"service-n3-mapping.py"))["adjust"](text)
    file.write_text(text, encoding="utf8", newline="\n")
    return dest


def build(k, vendor, soc, *, binding=False, owner=None):
    with tempfile.TemporaryDirectory() as folder:
        dest = stage(vendor, soc, Path(folder))
        tag = "BOUND" if binding else "N3"
        if binding:
            runpy.run_path(str(here/"service-binding.py"))["stage"](dest)
        if owner:
            assert binding
            tag = "GUARDED"
            guard = runpy.run_path(str(here/"service-guard.py"))
            guard["caller"](dest)
        goals = [part+".o" for part in compat["parts"]]
        subprocess.run(["make", "-s", "-k", "-j2", "ARCH=arm64", "LLVM=1", "M="+str(dest), *goals],
                       cwd=k, check=True)
        defined, imports, exports = set(), set(), set()
        for goal in goals:
            obj = dest/goal
            assert obj.read_bytes()[16:20] == b"\x01\x00\xb7\x00"
            nm = subprocess.check_output(["llvm-nm", "--format=posix", obj], text=True)
            uses = set()
            for line in nm.splitlines():
                name, kind, *_ = line.split()
                if kind == "U":
                    uses.add(name)
                elif kind.isupper():
                    defined.add(name)
                if name.startswith("__export_symbol_"):
                    exports.add(name.removeprefix("__export_symbol_"))
            print(tag+"_IMPORTS", goal, *sorted(uses), flush=True)
            imports.update(uses)
        need = imports-defined-{"__this_module"}
        assert exports == compat["api"] and not list(dest.rglob("*.ko"))
        assert not need & (compat["provider"] | {compat["listen"], "qtee_shmbridge_is_enabled",
                           "qtee_shmbridge_flush_shm_buf", "qtee_shmbridge_inv_shm_buf"})
        assert {"qcom_scm_qtee_invoke_smc", "qcom_scm_qtee_callback_response", "qcom_scm_is_available",
                "qcom_tzmem_bridge_active", compat["registration"]} <= need
        if binding:
            assert not need & {"qtee_shmbridge_register", "qtee_shmbridge_deregister"}
            assert {"qcom_tzmem_shm_bridge_create", "qcom_scm_shm_bridge_delete",
                    "mem_buf_dma_buf_copy_vmperm", "mem_buf_dma_buf_exclusive_owner"} <= need
            if owner:
                assert guard["api"] <= need
            runpy.run_path(str(here/"test-service-binding.py"))["test"](dest/"smcinvoke.c", owner)
        else:
            runpy.run_path(str(here/"test-service-n3.py"))["test"](dest/"smcinvoke.c")
            runpy.run_path(str(here/"test-service-mapping.py"))["test"](dest/"smcinvoke.c")
            runpy.run_path(str(here/"test-service-workers.py"))["test"](dest/"smcinvoke.c", True, n3=True)
        print(tag+"_EXPORTS", *sorted(exports))
        print(tag+"_EXTERNAL", *sorted(need))
        print("PASS non-legacy", tag, "caller only, no listener, link or device test.")
