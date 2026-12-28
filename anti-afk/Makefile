CXX ?= g++
CXXFLAGS = -std=c++23 -O2 -Wall -Wextra -Wpedantic
V3 ?= $(HOME)/.config/hypr/sober-click/v3
RUSH ?= ..
.PHONY: all check lab lab-tools
all: build/afk-v3.1.so build/afk.lua
build:
	mkdir -p build
build/text.o: src/text.cpp | build
	$(CXX) -std=c++23 -O2 -Wall -fPIC -fno-gnu-unique -fno-access-control $$(pkg-config --cflags hyprland) -c $< -o $@
build/afk-v3.1.so: src/afk.cpp src/policy.hpp build/text.o src/motion.hpp build/relative-pointer-server.h | build
	$(CXX) -std=c++23 -O2 -Wall -Ibuild -Isrc -fPIC -fno-gnu-unique -shared $$(pkg-config --cflags hyprland) $< build/text.o -o $@ -lwayland-server -llua
build/afk.lua: src/afk.lua | build
	install -m600 $< $@
build/policy: tests/policy.cpp src/policy.hpp | build
	$(CXX) -Isrc $(CXXFLAGS) $< -o $@
check: all build/policy
	luac -p src/afk.lua
	build/policy
	lua tests/policy.lua
build/relative-pointer-server.h: | build
	wayland-scanner server-header $$(pkg-config --variable=pkgdatadir wayland-protocols)/unstable/relative-pointer/relative-pointer-unstable-v1.xml $@
