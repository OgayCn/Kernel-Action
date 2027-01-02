// SPDX-License-Identifier: GPL-2.0-only
/* Diskless ARM64 virt only. Two processes and a real Binder FD transfer.
 * No Android binaries or services. New binderfs and devtmpfs on each boot.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/android/binder.h>
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/utsname.h>
#include <sys/wait.h>
#include <unistd.h>

enum { MAP_LEN = 1024 * 1024, ROW = 1200, HEIGHT = 2670, FRAME = ROW * HEIGHT * 4 };
#define TEST(expr) do { if (!(expr)) { \
	fprintf(stderr, "binder check line %d: %s errno=%d\n", __LINE__, #expr, errno); \
	_exit(2); \
} } while (0)

static int endpoint(const char *path, void **map)
{
	struct binder_version ver = {};
	int fd = open(path, O_RDWR | O_CLOEXEC);

	TEST(fd >= 0);
	TEST(ioctl(fd, BINDER_VERSION, &ver) == 0 && ver.protocol_version == 8);
	*map = mmap(NULL, MAP_LEN, PROT_READ, MAP_PRIVATE | MAP_NORESERVE, fd, 0);
	TEST(*map != MAP_FAILED);
	return fd;
}

static void command(int fd, uint32_t op, const void *data, size_t len)
{
	unsigned char raw[4 + sizeof(struct binder_transaction_data)];
	struct binder_write_read wr = {
		.write_size = sizeof(op) + len, .write_buffer = (uintptr_t)raw,
	};

	TEST(_IOC_SIZE(op) == len && wr.write_size <= sizeof(raw));
	memcpy(raw, &op, sizeof(op));
	if (len)
		memcpy(raw + sizeof(op), data, len);
	TEST(ioctl(fd, BINDER_WRITE_READ, &wr) == 0 && wr.write_consumed == wr.write_size);
}

static struct binder_transaction_data receive(int fd, void *map, uint32_t wanted)
{
	for (;;) {
		unsigned char raw[1024];
		struct binder_write_read wr = {
			.read_size = sizeof(raw), .read_buffer = (uintptr_t)raw,
		};

		TEST(ioctl(fd, BINDER_WRITE_READ, &wr) == 0);
		TEST(wr.read_consumed > 0 && wr.read_consumed <= sizeof(raw));
		for (size_t off = 0; off < wr.read_consumed;) {
			uint32_t op;
			struct binder_transaction_data tx;

			TEST(off + sizeof(op) <= wr.read_consumed);
			memcpy(&op, raw + off, sizeof(op));
			off += sizeof(op);
			if (op == BR_NOOP || op == BR_TRANSACTION_COMPLETE || op == BR_SPAWN_LOOPER)
				continue;
			if (op != wanted)
				fprintf(stderr, "unexpected response %#x\n", op);
			TEST(op == wanted && off + sizeof(tx) <= wr.read_consumed);
			memcpy(&tx, raw + off, sizeof(tx));
			TEST(!(tx.flags & TF_STATUS_CODE));
			TEST(tx.data_size <= MAP_LEN && tx.offsets_size <= MAP_LEN);
			TEST(tx.data.ptr.buffer - (uintptr_t)map <= MAP_LEN - tx.data_size);
			if (tx.offsets_size)
				TEST(tx.data.ptr.offsets - (uintptr_t)map <= MAP_LEN - tx.offsets_size);
			return tx;
		}
	}
}

static void pattern(int fd, uint32_t tag, int write_frame)
{
	uint64_t dir = write_frame ? DMA_BUF_SYNC_WRITE : DMA_BUF_SYNC_READ;
	struct dma_buf_sync sync = {.flags = dir | DMA_BUF_SYNC_START};
	uint32_t *pixels = mmap(NULL, FRAME, PROT_READ | (write_frame ? PROT_WRITE : 0), MAP_SHARED, fd, 0);

	TEST(pixels != MAP_FAILED);
	TEST(ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
	for (int y = 0; y < HEIGHT; ++y) {
		uint32_t *line = pixels + y * ROW;
		uint32_t color = tag + y;
		if (write_frame) {
			line[0] = color;
			line[ROW - 1] = ~color;
		} else {
			TEST(line[0] == color && line[ROW - 1] == ~color);
		}
	}
	sync.flags = dir | DMA_BUF_SYNC_END;
	TEST(ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync) == 0);
	TEST(munmap(pixels, FRAME) == 0);
}

struct message {
	struct binder_fd_object frame;
	uint64_t inode;
};

// Normal scheduling only. Distinct values separate the synchronous caller,
// the receiving process default and a lower-priority node floor.
enum { CLIENT_NICE = 3, SERVER_NICE = 9, NODE_NICE = 11, SLOW_NICE = 14 };

// Linux sched_attr v1. Keep policy and parameters while assigning distinct
// requests on either side. No vendor QoS node, other task or service involved.
struct task_attr {
	uint32_t size, policy;
	uint64_t flags;
	int32_t nice;
	uint32_t priority;
	uint64_t runtime, deadline, period;
	uint32_t low, high;
};
_Static_assert(sizeof(struct task_attr) == 56, "sched_attr v1");
static uint32_t local_low, local_high;

static void set_clamps(uint32_t low, uint32_t high)
{
	enum { KEEP_ALL = 0x18, CLAMP_BOTH = 0x60 };
	struct task_attr a = {
		.size = sizeof(a), .flags = KEEP_ALL | CLAMP_BOTH, .low = low, .high = high,
	};

	TEST(syscall(SYS_sched_setattr, 0, &a, 0) == 0);
	local_low = low;
	local_high = high;
}

static void priority_is(int expected)
{
	struct task_attr a = {};

	errno = 0;
	int actual = getpriority(PRIO_PROCESS, 0);
	if (actual != expected)
		fprintf(stderr, "nice=%d expected=%d\n", actual, expected);
	TEST(!errno && actual == expected);
	TEST(syscall(SYS_sched_getattr, 0, &a, sizeof(a), 0) == 0);
	TEST(a.policy == 0 && a.nice == expected && a.low == local_low && a.high == local_high);
}

static void producer(const char *path, const char *heap, int start)
{
	void *map;
	char ready;
	binder_size_t offset = 0;
	struct dma_heap_allocation_data a = {.len = FRAME, .fd_flags = O_RDWR | O_CLOEXEC};
	struct stat st;
	uint32_t result;

	alarm(12);
	TEST(read(start, &ready, 1) == 1 && ready == 'Y');
	TEST(setpriority(PRIO_PROCESS, 0, CLIENT_NICE) == 0);
	set_clamps(512, 896);
	priority_is(CLIENT_NICE);
	int binder = endpoint(path, &map);
	int allocator = open(heap, O_RDONLY | O_CLOEXEC);
	TEST(allocator >= 0 && ioctl(allocator, DMA_HEAP_IOCTL_ALLOC, &a) == 0);
	TEST(close(allocator) == 0 && fstat(a.fd, &st) == 0);
	pattern(a.fd, 0x321000, 1);
	struct message msg = {
		.frame = { .hdr.type = BINDER_TYPE_FD, .fd = a.fd }, .inode = st.st_ino,
	};
	struct binder_transaction_data send = {
		.target.handle = 0, .code = 41, .data_size = sizeof(msg), .offsets_size = sizeof(offset),
		.data.ptr = { (uintptr_t)&msg, (uintptr_t)&offset },
	};
	command(binder, BC_TRANSACTION, &send, sizeof(send));
	struct binder_transaction_data reply = receive(binder, map, BR_REPLY);
	TEST(reply.data_size == sizeof(result) && !reply.offsets_size);
	memcpy(&result, (void *)reply.data.ptr.buffer, sizeof(result));
	TEST(result == 42);
	command(binder, BC_FREE_BUFFER, &reply.data.ptr.buffer, sizeof(reply.data.ptr.buffer));
	pattern(a.fd, 0xabc000, 0);
	TEST(close(a.fd) == 0);
	priority_is(CLIENT_NICE);
	// The receiver checks that BC_REPLY restored its nice before we proceed.
	TEST(read(start, &ready, 1) == 1 && ready == 'A');
	set_clamps(640, 960);
	priority_is(CLIENT_NICE);
	send = (struct binder_transaction_data) {
		.target.handle = 0, .code = 43, .flags = TF_ONE_WAY,
		.data_size = sizeof(result), .data.ptr.buffer = (uintptr_t)&result,
	};
	command(binder, BC_TRANSACTION, &send, sizeof(send));
	TEST(read(start, &ready, 1) == 1 && ready == 'S');
	priority_is(CLIENT_NICE);
	TEST(setpriority(PRIO_PROCESS, 0, SLOW_NICE) == 0);
	set_clamps(64, 512);
	priority_is(SLOW_NICE);
	send.code = 44;
	send.flags = 0;
	command(binder, BC_TRANSACTION, &send, sizeof(send));
	reply = receive(binder, map, BR_REPLY);
	TEST(reply.data_size == sizeof(result) && !reply.offsets_size);
	memcpy(&result, (void *)reply.data.ptr.buffer, sizeof(result));
	TEST(result == 45);
	command(binder, BC_FREE_BUFFER, &reply.data.ptr.buffer, sizeof(reply.data.ptr.buffer));
	priority_is(SLOW_NICE);
	close(start);
	TEST(munmap(map, MAP_LEN) == 0 && close(binder) == 0);
	_exit(0);
}

/* The producer is blocked on the control pipe. Force an idle read without
 * adding another transaction that would apply its own priority. */
static void idle_read(int fd)
{
	int flags = fcntl(fd, F_GETFL);
	uint32_t buf[256];
	struct binder_write_read wr = {
		.read_size = sizeof(buf), .read_buffer = (uintptr_t)buf,
	};

	TEST(flags >= 0 && !(flags & O_NONBLOCK));
	TEST(!fcntl(fd, F_SETFL, flags | O_NONBLOCK));
	TEST(ioctl(fd, BINDER_WRITE_READ, &wr) == -1 && errno == EAGAIN);
	TEST(!fcntl(fd, F_SETFL, flags));
	priority_is(SERVER_NICE);
}

static void transfer(const char *path, const char *heap, int floor)
{
	int pipefd[2], status;
	int oneway = floor < SERVER_NICE ? floor : SERVER_NICE;
	void *map;
	struct stat st;
	struct flat_binder_object manager = {
		.hdr.type = BINDER_TYPE_BINDER, .flags = FLAT_BINDER_FLAG_ACCEPTS_FDS | floor,
	};

	TEST(pipe2(pipefd, O_CLOEXEC) == 0);
	pid_t pid = fork();
	TEST(pid >= 0);
	if (!pid) {
		close(pipefd[1]);
		producer(path, heap, pipefd[0]);
	}
	alarm(15);
	close(pipefd[0]);
	TEST(setpriority(PRIO_PROCESS, 0, SERVER_NICE) == 0);
	set_clamps(128, 768);
	priority_is(SERVER_NICE);
	int binder = endpoint(path, &map);
	TEST(ioctl(binder, BINDER_SET_CONTEXT_MGR_EXT, &manager) == 0);
	command(binder, BC_ENTER_LOOPER, NULL, 0);
	TEST(write(pipefd[1], "Y", 1) == 1);
	struct binder_transaction_data req = receive(binder, map, BR_TRANSACTION);
	struct message msg;
	binder_size_t offset;

	TEST(req.code == 41 && req.sender_pid == pid);
	priority_is(CLIENT_NICE);
	TEST(req.data_size == sizeof(msg) && req.offsets_size == sizeof(offset));
	memcpy(&offset, (void *)req.data.ptr.offsets, sizeof(offset));
	memcpy(&msg, (void *)req.data.ptr.buffer, sizeof(msg));
	TEST(offset == 0 && msg.frame.hdr.type == BINDER_TYPE_FD);
	int frame = (int)msg.frame.fd;
	TEST(fcntl(frame, F_GETFD) == FD_CLOEXEC && fstat(frame, &st) == 0);
	TEST(st.st_ino == msg.inode && st.st_size >= FRAME);
	command(binder, BC_FREE_BUFFER, &req.data.ptr.buffer, sizeof(req.data.ptr.buffer));
	pattern(frame, 0x321000, 0);
	pattern(frame, 0xabc000, 1);
	TEST(close(frame) == 0);
	uint32_t ack = 42;
	struct binder_transaction_data reply = {
		.data_size = sizeof(ack), .data.ptr.buffer = (uintptr_t)&ack,
	};
	command(binder, BC_REPLY, &reply, sizeof(reply));
	priority_is(SERVER_NICE);
	for (uint32_t code = 43; code <= 44; code++) {
		int async = code == 43;
		TEST(write(pipefd[1], async ? "A" : "S", 1) == 1);
		req = receive(binder, map, BR_TRANSACTION);
		TEST(req.code == code && !!(req.flags & TF_ONE_WAY) == async);
		TEST(req.data_size == sizeof(ack) && !req.offsets_size);
		TEST(!memcmp(&ack, (void *)req.data.ptr.buffer, sizeof(ack)));
		priority_is(async ? oneway : floor);
		command(binder, BC_FREE_BUFFER, &req.data.ptr.buffer, sizeof(req.data.ptr.buffer));
		priority_is(async ? oneway : floor);
		if (async) {
			idle_read(binder);
		} else {
			ack = 45;
			command(binder, BC_REPLY, &reply, sizeof(reply));
			priority_is(SERVER_NICE);
		}
	}
	close(pipefd[1]);
	TEST(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0);
	TEST(munmap(map, MAP_LEN) == 0 && close(binder) == 0);
	alarm(0);
	printf("BINDER NICE %s sync=3 reply=9 oneway=%d free=%d idle=9 floor=%d restored=9\n",
	       path, oneway, oneway, floor);
	printf("BINDER CLAMP %s receiver=128:768 sender=512:896,640:960,64:512\n", path);
	printf("BINDER PASS %s %s\n", path, heap);
	fflush(stdout);
}

int main(int argc, char **argv)
{
	struct utsname uts;
	const char model[] = "linux,dummy-virt";
	char buf[sizeof(model) + 1];
	int fd = open("/sys/firmware/devicetree/base/compatible", O_RDONLY | O_CLOEXEC);

	TEST(fd >= 0 && read(fd, buf, sizeof(buf)) == sizeof(model) && !memcmp(buf, model, sizeof(model)));
	TEST(close(fd) == 0 && getpid() != 1 && uname(&uts) == 0);
	TEST(!strncmp(uts.release, "7.3.6-android18-houji-", strlen("7.3.6-android18-houji-")));
	TEST(argc == 1 || (argc == 2 && !strcmp(argv[1], "--raise-floor")));
	int floor = argc == 1 ? NODE_NICE : 5;
	transfer("/dev/binder", "/dev/dma_heap/qcom,system", floor);
	transfer("/dev/hwbinder", "/dev/dma_heap/qcom,system-uncached", floor);
	transfer("/dev/vndbinder", "/dev/dma_heap/qcom,display", floor);
	return 0;
}
