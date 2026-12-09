#pragma once
int validation_add(int a, int b);
#if defined(_WIN32)
#  if defined(TEXT_SHARED_BUILD)
#    define TEXT_SHARED_API __declspec(dllexport)
#  else
#    define TEXT_SHARED_API __declspec(dllimport)
#  endif
#else
#  define TEXT_SHARED_API
#endif
extern "C" TEXT_SHARED_API int validation_shared_value();
