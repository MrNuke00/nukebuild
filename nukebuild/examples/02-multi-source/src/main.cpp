#include <iostream>

#include "greeter.h"

int main() {
    const std::string message = greeting();
    std::cout << message << " (" << count_vowels(message) << " vowels)" << std::endl;
    return 0;
}
