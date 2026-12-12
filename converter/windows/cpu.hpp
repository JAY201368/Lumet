// Clang vector types preserve Metal swizzles and per-component arithmetic.
// Only plain pointers and unsigned integers cross the DLL boundary.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <type_traits>

namespace {
using std::min;
using std::max;
using std::abs;
using std::floor;
using std::exp;
using std::log;
using std::sqrt;
using std::pow;
using uchar = unsigned char;
using ushort = unsigned short;
using uint = unsigned int;
using ulong = uint64_t;
using int2 = int __attribute__((ext_vector_type(2)));
using uint2 = uint __attribute__((ext_vector_type(2)));
using int3 = int __attribute__((ext_vector_type(3)));
using uint3 = uint __attribute__((ext_vector_type(3)));
using long3 = int64_t __attribute__((ext_vector_type(3)));
using ushort3 = ushort __attribute__((ext_vector_type(3)));
using float3 = float __attribute__((ext_vector_type(3)));
using float4 = float __attribute__((ext_vector_type(4)));

template<class T, class U> inline T vec(U value) {
    if constexpr (std::is_arithmetic_v<U>) return T(value);
    else return __builtin_convertvector(value, T);
}
template<class T, class... A> inline T vec(A... values) {
    using Element = std::remove_reference_t<decltype(T{}[0])>;
    return T{static_cast<Element>(values)...};
}
template<class T> inline T as_type(uint bits) { return __builtin_bit_cast(T, bits); }
template<class T> inline T mix(T a, T b, float t) { return a + (b-a)*t; }
inline float dot(float3 a, float3 b) { return a.x*b.x + a.y*b.y + a.z*b.z; }
inline bool any(int2 test) { return test.x || test.y; }
inline int2 abs(int2 v) { return __builtin_elementwise_abs(v); }
inline int3 abs(int3 v) { return __builtin_elementwise_abs(v); }
inline uint2 min(uint2 a, uint2 b) { return __builtin_elementwise_min(a, b); }
inline uint3 min(uint3 a, uint3 b) { return __builtin_elementwise_min(a, b); }
template<class T, class U> inline T clamp(T v, U low, U high) {
    return __builtin_elementwise_min(__builtin_elementwise_max(v, T(low)), T(high));
}
} // namespace

#ifdef _WIN32
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C"
#endif
#define constant const
#define device
#define thread
#define kernel inline
#define int2(...) vec<int2>(__VA_ARGS__)
#define uint2(...) vec<uint2>(__VA_ARGS__)
#define int3(...) vec<int3>(__VA_ARGS__)
#define uint3(...) vec<uint3>(__VA_ARGS__)
#define long3(...) vec<long3>(__VA_ARGS__)
#define ushort3(...) vec<ushort3>(__VA_ARGS__)
#define float3(...) vec<float3>(__VA_ARGS__)
#define float4(...) vec<float4>(__VA_ARGS__)
