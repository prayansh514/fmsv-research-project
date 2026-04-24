module c4(input a, b, output y);
    wire n1, n2;
    
    assign n1 = a & ~b;
    assign n2 = ~a & b;
    assign y = n1 | n2;
    
endmodule