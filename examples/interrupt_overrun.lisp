(defvar done 0)
(on-input
  (let ((c (read-byte)))
    (if (= c 10)
        (setq done 1)
        (write-byte c))))
(enable-input)
(while (= done 0) 0)
