# Two Factories sharing PostgreSQL

Run `sh tests/manual/shared_database/run.sh` with Docker Compose and a locally built
Factory image. Set `CODE_FACTORY_IMAGE` to choose a compatible base image. The probe
mounts this checkout's Python source into both containers and installs procps in
the test images so the real process registry can check process identity.

Alice and Bob have separate filesystems, Git checkout paths and PID namespaces.
They share one disposable PostgreSQL schema on an internal network. No host port,
agent account or forge credential is needed. The script removes its Compose project
and volumes on exit.

The fixture starts a real idle process and HTTP preview in Alice, then seeds their
database rows and a pending permission request. It compares Alice's control with
the shared records after Bob starts, opens the ticket, reads preview status, and
runs housekeeping. It checks the underlying processes directly on Alice. A second
live process exercises the authenticated Stop endpoint separately.

The script exits nonzero if observation changes the records or if Stop records an
exit while Alice's process is still alive. On the single-owner implementation this
is an expected regression failure. It does not run a model, test provider delivery,
or verify a permission-hook callback.
