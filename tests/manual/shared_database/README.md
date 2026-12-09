# Two Factories sharing PostgreSQL

Run `sh tests/manual/shared_database/run.sh` with Docker Compose and a locally built
Factory image. Set `CODE_FACTORY_IMAGE` to choose a compatible base image. The probe
mounts this checkout's Python source into both containers and installs procps in
the test images so the real process registry can check process identity.

Alice and Bob have separate filesystems, Git checkout paths and PID namespaces.
They share one disposable PostgreSQL schema on an internal network. No host port,
agent account or forge credential is needed. The script removes its Compose project
and volumes on exit.

Both installations use the public `track` command to register the same repository
name at different absolute paths. The fixture starts a real idle process and HTTP preview in Alice, then seeds their
database rows and a pending permission request. It compares Alice's control with
the shared records after Bob starts, opens the ticket, reads preview status, and
runs housekeeping. It checks the underlying processes directly on Alice. A second
live process exercises the authenticated Stop endpoint separately.

Each board has a distinct `CODE_FACTORY_FACTORY_ID`. The probe suspends Alice's
board before Bob requests a stop. It checks that the process stays alive and
the run stays open until Alice resumes, then waits for her keeper to record
the exit. It exercises shared database ownership with seeded runs. Provider
delivery, agent scheduling, and permission-hook callbacks need separate probes.
