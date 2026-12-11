import {Link,Navigate} from "react-router-dom";
export function StockDecision({symbol,initialOpen=false}:{symbol:string;initialOpen?:boolean}){
  const to="/stock/"+encodeURIComponent(symbol);
  return initialOpen?<Navigate replace to={to}/>:<Link to={to}>个股作战室</Link>;
}
