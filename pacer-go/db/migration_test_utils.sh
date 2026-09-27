#!/bin/bash  
# Helper to understand test divisor pattern by looking at running_number mapping needed for tests 1-6, then see if there's a clean formula

echo "Testing what the divisor should be based on: position % something" 

for i in 1 2 3 4 5 6; do
    case $i in
        *[09]) echo "$i -> multiple of 9 or div by 3?" ;; # just placeholder, wrong approach
    esac
    
done
