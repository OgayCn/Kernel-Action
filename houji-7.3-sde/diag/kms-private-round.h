/* SPDX-License-Identifier: GPL-2.0-only */
/* Third pass only. No modeset, file-backed page-flip event, standard
 * OUT_FENCE_PTR or extra vblank query. The previous pass ends at buffer 0.
 */
static int private_round(const sigset_t *command, int fd, uint32_t connector,
			 const struct drm_mode_crtc *set, struct buf b[2], const uint32_t *rows)
{
	struct private_path p;
	sigset_t pending;
	double end, start;
	int sig;

	if (screen.commits != 2 * FLIPS || screen.sync_ok != 2 * FLIPS ||
	    !connector || screen.crtc != set->crtc_id || !b[0].fb || !b[1].fb ||
	    b[0].fb == b[1].fb || !rows || !command || FLIPS % 2)
		return 1;
	if (private_prepare(&p, fd, connector)) {
		say("PRIVATE property discovery FAILED");
		return 1;
	}
	/* Consume exactly one subsequent authorization after the supervisor
	 * verifies the two standard passes and captures a stable baseline. */
	if (sigpending(&pending) || sigismember(&pending, SIGUSR1) ||
	    sigismember(&pending, SIGUSR2))
		return 1;
	end = now() + 30.;
	say("PRIVATE READY");
	for (;;) {
		double left = end - now();
		struct timespec timeout;

		if (left <= 0)
			return 124;
		timeout.tv_sec = (time_t)left;
		timeout.tv_nsec = (long)((left - timeout.tv_sec) * 1e9);
		sig = sigtimedwait(command, NULL, &timeout);
		if (sig < 0 && errno == EINTR)
			continue;
		if (sig < 0 && errno == EAGAIN)
			return 124;
		if (sig != SIGUSR1 || sigpending(&pending) || sigismember(&pending, SIGUSR1) ||
		    sigismember(&pending, SIGUSR2))
			return 1;
		if (now() >= end)
			return 124;
		break;
	}

	say("PRIVATE BEGIN release retire");
	start = now();
	for (unsigned int n = 1; n <= FLIPS; ++n) {
		struct buf *back = &b[n & 1];
		int rc;

		if (now() - start >= 8.)
			return 124;
		if (sync_write(back, 0))
			return 1;
		move_line(back, rows, set->mode.hdisplay, set->mode.vdisplay, n);
		if (sync_write(back, 1))
			return 1;
		rc = private_update(&p, fd, back->fb);
		if (rc) {
			say("PRIVATE stopped at %u commits=%u pairs=%u rc=%d",
			    n, p.commits, p.pairs, rc);
			return rc;
		}
		if (p.commits != n || p.pairs != n)
			return 1;
	}
	double elapsed = now() - start;
	if (elapsed <= 0 || elapsed > 8.)
		return 124;
	say("PRIVATE verified commits=%u pairs=%u elapsed_us=%u", p.commits, p.pairs,
	    (unsigned int)(elapsed * 1e6));
	return 0;
}
