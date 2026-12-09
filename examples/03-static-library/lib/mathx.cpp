#include "mathx.h"

namespace mathx {

int square(int value) {
    return value * value;
}

int cube(int value) {
    return value * square(value);
}

}  // namespace mathx
