import simd
let b:Float=3.8203125, r:Float=1.4140625
let g=b*r
let k:Float=1/((b+g)+r)
let v=SIMD3<Float>(b*k,g*k,r*k)
let m=simd_float3x3(columns:(v,SIMD3<Float>(0.5,-0.5,0),SIMD3<Float>(0,-0.5,0.5)))
let i=simd_inverse(m)
// Same platform simd inverse called by the original host, isolated from it.
precondition(i.columns.1.y.bitPattern == (-2*v.x).bitPattern)
precondition(i.columns.1.z.bitPattern == (-2*v.z).bitPattern)
print("Fixed inverse gains bit-exact: \(i.columns.1.y), \(i.columns.1.z)")
