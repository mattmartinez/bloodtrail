# AGENTS.md

- Stay offline and use only `std`. Never use `std.crypto`, add a package dependency, or widen the layers `main` provides. Blood's crypto and TLS are unaudited.
- Never describe output as verified or as the root cause. Accurate citations do not prove cause.
- Comment only on behavior forced by an external log format, Blood, or the platform. Put everything else in names, types, or tests.
