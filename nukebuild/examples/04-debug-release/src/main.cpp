#include <iostream>

int main() {
#ifdef NDEBUG
    std::cout << "release build";
#else
    std::cout << "debug build";
#endif
#ifdef SHOWCASE_FAST
    std::cout << " (fast path enabled)";
#endif
    std::cout << std::endl;
    return 0;
}
