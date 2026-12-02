# bubblewrap 0.8.0 defines its own bool type, which is a keyword in C23 (the
# default of GCC 15). Build as C17 until the recipe moves to a release that
# fixes this upstream.
CFLAGS:append = " -std=gnu17"
