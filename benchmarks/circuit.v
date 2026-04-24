module top(input a, b, c, output y);
  wire w1;
  assign w1 = a & b;
  assign y = w1 | c;
endmodule