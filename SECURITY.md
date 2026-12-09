# Security policy

DupliKay processes local video files with FFmpeg. Treat untrusted video files with the same care as any input to FFmpeg, and keep FFmpeg up to date.

The optional HTTP API (`duplikay-web`) has no authentication and listens on localhost only by default. Do not expose it to untrusted networks.

To report a vulnerability, use GitHub's private vulnerability reporting on this repository (Security tab, "Report a vulnerability"). Please do not open a public issue for security problems.
