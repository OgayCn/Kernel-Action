// SPDX-License-Identifier: GPL-2.0-only
/* Diskless QEMU only. Down dummy parent, two local links, no packets or routes. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/if_link.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/utsname.h>
#include <unistd.h>

#define CHECK(x) do { if (!(x)) { \
	fprintf(stderr, "rmnet test line %d errno=%d\n", __LINE__, errno); exit(1); \
} } while (0)

struct msg {
	struct nlmsghdr h;
	struct ifinfomsg link;
	unsigned char attrs[256];
};

static struct rtattr *add(struct msg *m, unsigned type, const void *data, size_t size)
{
	size_t pos = NLMSG_ALIGN(m->h.nlmsg_len);
	size_t len = RTA_LENGTH(size);
	struct rtattr *r;

	CHECK(pos + RTA_ALIGN(len) <= sizeof(*m));
	r = (void *)((unsigned char *)m + pos);
	r->rta_type = type;
	r->rta_len = len;
	if (size)
		memcpy(RTA_DATA(r), data, size);
	m->h.nlmsg_len = pos + RTA_ALIGN(len);
	return r;
}

static void end(struct msg *m, struct rtattr *r)
{
	r->rta_len = (unsigned char *)m + m->h.nlmsg_len - (unsigned char *)r;
}

static void link_op(int fd, const char *name, unsigned parent, uint16_t mux, int create)
{
	static unsigned seq;
	struct sockaddr_nl kernel = { .nl_family = AF_NETLINK };
	struct msg m = {
		.h = { .nlmsg_type = create ? RTM_NEWLINK : RTM_DELLINK,
		       .nlmsg_flags = NLM_F_REQUEST | NLM_F_ACK, .nlmsg_seq = ++seq,
		       .nlmsg_len = NLMSG_LENGTH(sizeof(struct ifinfomsg)) },
	};
	struct { struct nlmsghdr h; struct nlmsgerr e; unsigned char pad[512]; } reply;

	if (create) {
		const char *kind = parent ? "rmnet" : "dummy";
		struct rtattr *info;

		CHECK(!if_nametoindex(name));
		m.h.nlmsg_flags |= NLM_F_CREATE | NLM_F_EXCL;
		add(&m, IFLA_IFNAME, name, strlen(name)+1);
		if (parent)
			add(&m, IFLA_LINK, &parent, sizeof(parent));
		info = add(&m, IFLA_LINKINFO, NULL, 0);
		add(&m, IFLA_INFO_KIND, kind, strlen(kind)+1);
		if (parent) {
			struct rtattr *data = add(&m, IFLA_INFO_DATA, NULL, 0);

			add(&m, IFLA_RMNET_MUX_ID, &mux, sizeof(mux));
			end(&m, data);
		}
		end(&m, info);
	} else {
		m.link.ifi_index = if_nametoindex(name);
		CHECK(m.link.ifi_index > 0);
	}
	CHECK(sendto(fd, &m, m.h.nlmsg_len, 0, (void *)&kernel, sizeof(kernel)) == m.h.nlmsg_len);
	CHECK(recv(fd, &reply, sizeof(reply), 0) >= (ssize_t)NLMSG_LENGTH(sizeof(struct nlmsgerr)));
	CHECK(reply.h.nlmsg_seq == seq && reply.h.nlmsg_type == NLMSG_ERROR);
	if (reply.e.error)
		fprintf(stderr, "%s create=%d error=%d\n", name, create, reply.e.error);
	CHECK(!reply.e.error);
	CHECK(!!if_nametoindex(name) == create);
}

int main(void)
{
	struct utsname uts;
	char buf[32] = {0};
	int fd = open("/sys/firmware/devicetree/base/compatible", O_RDONLY | O_CLOEXEC);

	CHECK(fd >= 0 && read(fd, buf, sizeof(buf)) == sizeof("linux,dummy-virt"));
	CHECK(!memcmp(buf, "linux,dummy-virt", sizeof("linux,dummy-virt")) && !close(fd));
	CHECK(getpid() != 1 && !uname(&uts));
	CHECK(!strncmp(uts.release, "7.3.6-android18-houji-", strlen("7.3.6-android18-houji-")));
	alarm(10);
	fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_ROUTE);
	CHECK(fd >= 0);
	link_op(fd, "ci_parent", 0, 0, 1);
	unsigned parent = if_nametoindex("ci_parent");
	CHECK(parent);
	link_op(fd, "ci_mux1", parent, 1, 1);
	link_op(fd, "ci_mux2", parent, 2, 1);
	unsigned second = if_nametoindex("ci_mux2");
	CHECK(second && second != if_nametoindex("ci_mux1"));
	link_op(fd, "ci_mux1", 0, 0, 0);
	CHECK(if_nametoindex("ci_mux2") == second);
	link_op(fd, "ci_mux1", parent, 1, 1);
	link_op(fd, "ci_mux2", 0, 0, 0);
	link_op(fd, "ci_mux1", 0, 0, 0);
	link_op(fd, "ci_parent", 0, 0, 0);
	CHECK(!close(fd));
	puts("MOBILE mux=2 reuse=1 cleanup=ok");
	return 0;
}
