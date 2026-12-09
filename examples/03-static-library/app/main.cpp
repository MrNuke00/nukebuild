#include <iostream>

#include "mathx.h"

int main() {
    for (int value = 1; value <= 5; ++value) {
        std::cout << value << "^2 = " << mathx::square(value)
                  << ", ^3 = " << mathx::cube(value) << std::endl;
    }
    return 0;
}
