module mux21(input a, b, sel, output y);
  wire not_sel, w1, w2;
  
  assign not_sel = ~sel;    
  assign w1 = a & not_sel;    
  assign w2 = b & sel;        
  assign y = w1 | w2;        
  
endmodule