#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Bound the staged table walk, accounting and cleanup to the requested prefix."""
validate = """
static int check_assignment_span(struct sg_table *table, unsigned int count)
{
	struct scatterlist *sg;
	unsigned int i;

	if (!table || !table->sgl || !count || count > table->nents ||
	    (table->orig_nents && table->orig_nents != table->nents))
		return -EINVAL;
	sg = table->sgl;
	for (i = 0; i < count; ++i) {
		if (!sg || !sg_page(sg) || sg->offset || !sg->length ||
		    !PAGE_ALIGNED(sg->length))
			return -EINVAL;
		sg = sg_next(sg);
	}
	return 0;
}
"""


def stage(out):
    file = out/"secure_buffer.c"
    text = file.read_text()

    def edit(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise ValueError("review table walk "+old)
        text = text.replace(old, new)

    start = "static unsigned int get_batches_from_sgl("
    edit(start, validate+"\n"+start)
    edit("struct scatterlist **next_sgl)", "struct scatterlist **next_sgl, unsigned int remaining)")
    edit("while (curr_sgl && i < BATCH_MAX_SECTIONS &&",
         "while (i < remaining && curr_sgl && i < BATCH_MAX_SECTIONS &&")
    edit("curr_sgl, &next_sgl);", "curr_sgl, &next_sgl, nents - batch_start);")
    edit("new_source_nelems = sizeof(*destvms) / destvms_size_bytes;", """if (!destvms || !destvms_size_bytes || destvms_size_bytes > PAGE_SIZE ||
	    destvms_size_bytes % sizeof(*destvms))
		return -EINVAL;
	new_source_nelems = destvms_size_bytes / sizeof(*destvms);""")
    edit("source_size_bytes > sizeof(*source_vmids)", "source_size_bytes != sizeof(*source_vmids)")
    edit("/* Attempt to reclaim the i - 1 entries we already assigned */",
         "/* batch_start is the number of completed entries, independent of batch size. */")
    edit("rollback_batched_assign(table, batch_start - 1,", "rollback_batched_assign(table, batch_start,")
    edit("div64_u64(total_delta, i)", "i ? div64_u64(total_delta, i) : 0")
    edit("set_each_page_of_sg(struct sg_table *table, u64 flag)",
         "set_each_page_of_sg(struct sg_table *table, unsigned int count, u64 flag)")
    edit("for_each_sg(table->sgl, sg, table->nents, i)", "for_each_sg(table->sgl, sg, count, i)")
    for value in ("SECURE_PAGE_MAGIC", "0"):
        edit("set_each_page_of_sg(table, "+value+")", "set_each_page_of_sg(table, sg_nents_to_assign, "+value+")")
    edit("""	if (!table || !table->sgl || !source_vm_list || !source_nelems ||
	    !dest_vmids || !dest_perms || !dest_nelems || !table->nents)""",
         """	if (check_assignment_span(table, sg_nents_to_assign) ||
	    !source_vm_list || source_nelems <= 0 ||
	    !dest_vmids || !dest_perms || dest_nelems <= 0)""")
    mark = "\tret = hyp_assign_table_notify(table,"
    edit(mark, """	if (!table || check_assignment_span(table, table->nents) ||
	    !source_vm_list || source_nelems <= 0 ||
	    !dest_vmids || !dest_perms || dest_nelems <= 0)
		return -EINVAL;

"""+mark)
    file.write_text(text, encoding="utf8", newline="\n")
