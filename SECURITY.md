# Security policy

DupliKay processes local video files with FFmpeg. Treat untrusted video files with the same care as any input to FFmpeg, and keep FFmpeg up to date.

The optional HTTP API (`duplikay-web`) has no authentication and listens on localhost only by default. Do not expose it to untrusted networks.

Questions and bug reports go through GitHub Issues: <https://github.com/GameOwerMedia/duplikay-app/issues>.

To report a vulnerability, open a private GitHub security advisory: <https://github.com/GameOwerMedia/duplikay-app/security/advisories/new>. Please do not open a public issue for security problems.
