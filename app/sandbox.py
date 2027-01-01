"""Trusted isolated bootstrap. No project import or environment before confinement."""

import ctypes as c
import errno
import fcntl
import json
import os
import resource
import runpy
import sys
import sysconfig
from pathlib import Path

libc = c.CDLL(None, use_errno=True)


def require(result):
    if result < 0:
        raise OSError(c.get_errno(), "Isolation unavailable")
    return result


def confine(work, temp, site):
    if not os.getuid():
        raise PermissionError
    require(libc.prctl(38, 1, 0, 0, 0))  # no_new_privs
    sec = c.CDLL("libseccomp.so.2")
    sec.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(sec.seccomp_init(0x50000 | errno.EPERM))
    if not ctx:
        raise RuntimeError
    # Single process, no exec, sockets, signals to other tasks, namespace or IPC operations.
    allowed = """read write close fstat newfstatat stat lstat statx getdents64
    openat open lseek pread64 pwrite64 readv writev access faccessat faccessat2
    readlink readlinkat getcwd chdir fchdir mkdir mkdirat rmdir unlink unlinkat
    rename renameat renameat2 ftruncate truncate fsync fdatasync dup dup2 dup3
    mmap mprotect mremap munmap brk madvise futex getrandom clock_gettime
    clock_nanosleep nanosleep gettimeofday time getpid getppid getuid getgid
    geteuid getegid gettid getgroups uname sysinfo getrusage times
    rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack setitimer alarm
    poll ppoll select pselect6 epoll_create1 epoll_ctl epoll_wait epoll_pwait
    pipe pipe2 sched_yield sched_getaffinity exit exit_group restart_syscall"""
    for name in allowed.split():
        num = sec.seccomp_syscall_resolve_name(name.encode())
        if num >= 0:
            require(sec.seccomp_rule_add(ctx, 0x7FFF0000, num, 0))
    # scandir(fd) duplicates directory descriptors. Permit only descriptor operations.
    syscall = sec.seccomp_syscall_resolve_name(b"fcntl")
    for command in [fcntl.F_DUPFD_CLOEXEC, fcntl.F_GETFD, fcntl.F_SETFD, fcntl.F_GETFL]:
        comparison = (c.c_uint32 * 6)(1, 4, command, 0, 0, 0)
        require(
            sec.seccomp_rule_add_array(ctx, 0x7FFF0000, syscall, 1, c.byref(comparison))
        )
    # Landlock ABI 3 adds truncate mediation. Handle every v3 filesystem right.
    if libc.syscall(444, 0, 0, 1) < 3:
        raise RuntimeError("Landlock ABI 3 required")
    mask = c.c_uint64((1 << 15) - 1)
    rules = require(libc.syscall(444, c.byref(mask), 8, 0))
    read = (1 << 2) | (1 << 3)
    write = read | (1 << 1) | (1 << 4) | (1 << 5) | (1 << 7) | (1 << 8) | (1 << 14)
    for folder, rights in [
        (Path(sysconfig.get_path("stdlib")), read),
        (work, read),
        (temp, write),
        (site, read),
    ]:
        if folder is None:
            continue
        fd = os.open(folder, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
        rule = (c.c_uint64 * 2)(rights, fd)
        require(libc.syscall(445, rules, 1, c.byref(rule), 0))
        os.close(fd)
    require(libc.syscall(446, rules, 0))
    os.close(rules)
    for kind, value in [
        (resource.RLIMIT_AS, 192 << 20),
        (resource.RLIMIT_FSIZE, 4 << 20),
        (resource.RLIMIT_NOFILE, 48),
        (resource.RLIMIT_NPROC, 1),
        (resource.RLIMIT_CORE, 0),
    ]:
        resource.setrlimit(kind, (value, value))
    require(sec.seccomp_load(ctx))


if __name__ == "__main__":
    request = json.load(sys.stdin)
    work = Path.cwd()
    temp = Path(request["temp"])
    site = request["site"]
    try:
        if libc.prctl(1, 9, 0, 0, 0) != 0 or os.getppid() != request["parent"]:
            raise RuntimeError
        confine(work, temp, site)
    except (RuntimeError, OSError):
        print(
            "Isolation unavailable. Require Landlock ABI 3 and libseccomp.",
            file=sys.stderr,
        )
        sys.exit(125)
    os.environ.clear()
    os.environ.update(request["env"], HOME=str(temp), TMPDIR=str(temp))
    sys.argv = [str(work / request["script"]), *request["args"]]
    sys.path[:0] = [str(Path(sys.argv[0]).parent), str(work)]
    if site:
        sys.prefix = sys.exec_prefix = str(Path(site).parents[2])
        sys.path.append(site)
    runpy.run_path(sys.argv[0], run_name="__main__")
