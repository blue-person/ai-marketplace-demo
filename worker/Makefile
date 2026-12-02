# Compiler that the environment can override
CXX      ?= g++

# Hardening flags with the stack and format protections
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wformat=2 -Werror=format-security -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3 \
            -D_GLIBCXX_ASSERTIONS -fstack-clash-protection -fstack-protector-strong -fcf-protection=full -fPIE

# Linker flags for a position independent executable with read only relocations
LDFLAGS  ?= -pie -Wl,-z,noexecstack -Wl,-z,relro -Wl,-z,now -Wl,--as-needed -Wl,--no-copy-dt-needed-entries

# Libraries used at link time
LDLIBS   := -lcurl

# Build the robot binary from its source
robot: src/robot.cpp
	$(CXX) $(CXXFLAGS) $< -o $@ $(LDFLAGS) $(LDLIBS)

# Remove the built binary
clean:
	rm -f robot

.PHONY: clean
