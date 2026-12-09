#include "greeter.h"

int count_vowels(const std::string& text) {
    int vowels = 0;
    for (char character : text) {
        char lower = static_cast<char>(character | 0x20);
        if (lower == 'a' || lower == 'e' || lower == 'i' || lower == 'o' || lower == 'u') {
            ++vowels;
        }
    }
    return vowels;
}
