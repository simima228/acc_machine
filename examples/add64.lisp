(defun unsigned-less (a b)
  (< (logxor a 2147483648) (logxor b 2147483648)))

(defun add64 (ahi alo bhi blo)
  (let ((low (+ alo blo)))
    (let ((high (+ (+ ahi bhi) (unsigned-less low alo))))
      (print-int high)
      (write-byte 32)
      (print-int low))))

; 0x00000000_FFFFFFFF + 0x00000000_00000001
(add64 0 4294967295 0 1)
