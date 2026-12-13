(defvar done 0)
(on-input
  (let ((c (read-byte)))
    (if c (write-byte c) (setq done 1))))
(enable-input)
(while (= done 0) 0)
