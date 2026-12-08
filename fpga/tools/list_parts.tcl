puts "=== Artix-7 200T parts available ==="
foreach p [lsort [get_parts -quiet {xc7a200t*}]] {
    puts $p
}
puts "=== done ==="
exit 0
