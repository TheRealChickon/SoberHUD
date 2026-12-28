CPPFLAGS = -Isrc -Ibuild
.PHONY: all check afk
all: build/rush-input-v3.1.so afk build/edges
afk:
	$(MAKE) -C anti-afk
build:
	mkdir -p build
build/edges: src/edges.cpp src/capture.cpp src/frame.hpp src/capture.hpp build/export.o build/export.h
	$(CXX) -std=c++23 -O2 -Ibuild -Isrc src/edges.cpp src/capture.cpp build/export.o -lwayland-client -o $@
check: all
	$(MAKE) -C anti-afk check
	luac -p src/controller.lua
	lua tests/recovery.lua
	@d=$$(mktemp -d /tmp/sober-test.XXXXXXXX); trap 'rm -rf "$$d"' EXIT; mkdir -p "$$d/.local/share/sober-hud"; HOME="$$d" HUD_TEST_HOME="$$d" XDG_RUNTIME_DIR="$$d" lua tests/controller.lua
	python3 -B tests/session_test.py
	python3 -B tests/update_test.py
	python3 -B tests/layout.py
build/export.h: src/export.xml | build
	wayland-scanner client-header $< $@
build/export.c: src/export.xml | build
	wayland-scanner private-code $< $@
build/export.o: build/export.c
	$(CC) -c -O2 $< -o $@
build/rush-input-v3.1.so: src/rush_input.cpp src/frame.hpp anti-afk/src/motion.hpp build/relative-pointer-server.h | build
	$(CXX) $(CPPFLAGS) -std=c++23 -O2 -Wall -fPIC -fno-gnu-unique -shared $$(pkg-config --cflags hyprland) $< -o $@ -lwayland-server -llua
build/relative-pointer-server.h: | build
	wayland-scanner server-header $$(pkg-config --variable=pkgdatadir wayland-protocols)/unstable/relative-pointer/relative-pointer-unstable-v1.xml $@
