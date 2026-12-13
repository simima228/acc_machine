(defvar n 0)
(defvar negative 0)
(defvar ready 0)
(on-input
  (let ((c (read-byte)))
    (if (= c 10) (setq ready 1)
        (if (= c 45) (setq negative 1)
            (setq n (+ (* n 10) (- c 48)))))))
(enable-input)
(while (= ready 0) 0)

(defun collatz-length (low)
  (if (<= low 0) -1
      (let ((high 0) (steps 0))
        (while (logior high (!= low 1))
          (if (logand low 1)
              ; Split low into 16-bit digits to carry into high.
              (let ((bottom (+ (* (logand low 65535) 3) 1)))
                (let ((top (+ (* (logand (shiftr low 16) 65535) 3)
                              (shiftr bottom 16))))
                  (setq low (logior (shiftl top 16) (logand bottom 65535)))
                  (setq high (+ (* high 3) (shiftr top 16)))))
              (progn
                (setq low (logior (logand (shiftr low 1) 2147483647)
                                  (shiftl (logand high 1) 31)))
                (setq high (logand (shiftr high 1) 2147483647))))
          (setq steps (+ steps 1)))
        steps)))
(print-int (if negative -1 (collatz-length n)))
