/**
 * StableOpt Smart Contract Deployment
 * 
 * Deploys: StableOptFactory + initial vault configuration
 * 
 * Usage:
 *   # Deploy to Base Sepolia (FREE testnet):
 *   npx hardhat run scripts/deploy.js --network baseSepolia
 * 
 *   # Deploy to Base Mainnet (~$1-2):
 *   npx hardhat run scripts/deploy.js --network base
 */

const { ethers } = require("hardhat");

// Known stablecoin addresses on Base
const STABLECOINS = {
  base: {
    USDC: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
    USDbC: "0xd9aAEc86B65D86f6A7B5B1b0c42FFA531710b6CA",
    DAI: "0x50c5725949A6F0c72E6C4a641F24049A917DB0Cb",
  },
  baseSepolia: {
    // Use mock tokens for testnet
    USDC: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  },
  mainnet: {
    USDC: "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
    USDT: "0xdAC17F958D2ee523a2206206994597C13D831ec7",
    DAI: "0x6B175474E89094C44Da98b954EedeAC495271d0F",
  },
};

async function main() {
  const [deployer] = await ethers.getSigners();
  const network = hre.network.name;
  
  console.log("=".repeat(60));
  console.log("  StableOpt Deployment");
  console.log("=".repeat(60));
  console.log(`  Network:  ${network}`);
  console.log(`  Deployer: ${deployer.address}`);
  
  const balance = await ethers.provider.getBalance(deployer.address);
  console.log(`  Balance:  ${ethers.formatEther(balance)} ETH`);
  console.log("=".repeat(60));

  // 1. Deploy Factory
  console.log("\n📦 Deploying StableOptFactory...");
  const Factory = await ethers.getContractFactory("StableOptFactory");
  const factory = await Factory.deploy(deployer.address); // deployer = initial engine
  await factory.waitForDeployment();
  const factoryAddress = await factory.getAddress();
  console.log(`   Factory deployed: ${factoryAddress}`);

  // 2. Approve stablecoins
  const coins = STABLECOINS[network] || STABLECOINS.base;
  console.log("\n🪙 Approving stablecoins...");
  for (const [symbol, address] of Object.entries(coins)) {
    const tx = await factory.approveAsset(address);
    await tx.wait();
    console.log(`   ✅ ${symbol}: ${address}`);
  }

  // 3. Deploy a demo vault
  console.log("\n🏗️  Creating demo USDC vault...");
  const usdcAddress = coins.USDC || coins.USDbC;
  const createTx = await factory.createVault(
    usdcAddress,
    "StableOpt USDC Vault",
    "soUSDC",
    5000,  // 50% max exposure
    500,   // 5% buffer
    70     // min risk score 70 (Balanced)
  );
  const receipt = await createTx.wait();
  
  // Parse VaultCreated event
  const event = receipt.logs.find(log => {
    try {
      return factory.interface.parseLog(log)?.name === "VaultCreated";
    } catch { return false; }
  });
  
  let vaultAddress = "Check events";
  if (event) {
    const parsed = factory.interface.parseLog(event);
    vaultAddress = parsed.args.vault;
  }
  
  console.log(`   Vault deployed: ${vaultAddress}`);

  // Summary
  console.log("\n" + "=".repeat(60));
  console.log("  ✅ DEPLOYMENT COMPLETE");
  console.log("=".repeat(60));
  console.log(`  Factory:  ${factoryAddress}`);
  console.log(`  Vault:    ${vaultAddress}`);
  console.log(`  Network:  ${network}`);
  console.log("=".repeat(60));
  
  // Save addresses
  const fs = require("fs");
  const addresses = {
    network,
    factory: factoryAddress,
    demoVault: vaultAddress,
    stablecoins: coins,
    deployer: deployer.address,
    timestamp: new Date().toISOString(),
  };
  
  fs.writeFileSync(
    `deployments/${network}.json`,
    JSON.stringify(addresses, null, 2)
  );
  console.log(`\n  Addresses saved to deployments/${network}.json`);
}

main()
  .then(() => process.exit(0))
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
