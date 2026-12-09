#include "library_api.hpp"
int main() { return validation_add(5, 7) == 12 && validation_shared_value() == 7 ? 0 : 1; }
